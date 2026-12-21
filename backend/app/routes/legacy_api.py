"""Legacy `/api` compatibility router.

Restores the exact endpoint contract of the original monolith backend
(preserved in `_backup_20251216/backend/app/main.py`) on top of the modular
FastAPI app and the async SQLAlchemy database:

* The compiled MT5 bridge EA (v1.2, running on the live VPS) posts to
  `/api/mt5-feed` and `/api/ea-webhook` with the secret in the JSON body —
  that contract cannot change, so these routes are shape-compatible with the
  legacy ones, including the strict 401-when-secret-unset-or-mismatched check.
* The Vue frontend (src/api/client.js) consumes the same legacy shapes
  documented in frontend/src/types/api.d.ts ("Legacy" namespace).

Response signal dicts are legacy-shaped: flat trade fields plus the meta
fields (engine_mode, data_source, regime, session_kh, rr_tp1/rr_tp2, reasons,
warnings, indicators, summary_kh) flattened to the top level, matching the
legacy `_row_to_dict`.
"""

from __future__ import annotations

import asyncio
import hmac
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select

from app.config import get_settings, update_env_values
from app.database import (
    Signal,
    _signal_to_legacy_dict,
    insert_signal,
    session_scope,
    update_signal_outcome,
    utc_now_iso,
)
from app.models import (
    CloseSignalRequest,
    EAWebhookPayload,
    MT5FeedPayload,
    ScanRequest,
    SettingsUpdateRequest,
)
from app.services.account_risk import (
    get_account_risk_status,
    pop_pending_dd_alert,
    update_account_snapshot,
)
from app.services.ai_analyzer import analyze_market_setup, review_ea_signal
from app.services.auto_scanner import (
    configure_auto_scanner,
    get_auto_scanner_status,
    run_auto_scan_once,
)
from app.services.ea_strategies import evaluate_all_three_eas
from app.services.event_bus import event_bus
from app.services.grader import grade_open_signals_once
from app.services.indicators import compute_indicators
from app.services.market_data import (
    HTF_MAP,
    SUPPORTED_SYMBOLS,
    fetch_all_tickers,
    fetch_candles,
    fetch_live_price,
    ingest_mt5_feed,
    normalize_mt5_symbol,
)
from app.services.news_calendar import fetch_macro_news
from app.services.sessions import get_session_windows
from app.services.telegram_service import (
    is_telegram_configured,
    notify_daily_dd_guard,
    notify_new_signal,
    notify_signal_outcome,
    send_telegram_message,
)

router = APIRouter(prefix="/api", tags=["legacy-api"])

KH_TZ = timezone(timedelta(hours=7))

# meta_data keys that legacy rows exposed as top-level columns/JSON fields.
_META_TOP_LEVEL_KEYS = (
    "engine_mode",
    "data_source",
    "regime",
    "session_kh",
    "rr_tp1",
    "rr_tp2",
    "reasons",
    "warnings",
    "indicators",
    "summary_kh",
    "close_price",
    "tp1_hit",
)


# ============================================================================
# Legacy-shaped helpers (new DB stores meta fields in JSON; legacy rows were flat)
# ============================================================================


def _legacy_shape(sig: Signal) -> dict[str, Any]:
    d = _signal_to_legacy_dict(sig)
    meta = sig.meta_data or {}
    for key in _META_TOP_LEVEL_KEYS:
        if key in meta:
            d[key] = meta[key]
    d["summary_en"] = sig.ai_reasoning or ""
    d.setdefault("summary_kh", "")
    d.setdefault("engine_mode", sig.source)
    d.setdefault("data_source", "unknown")
    d.setdefault("regime", "")
    d.setdefault("session_kh", "")
    d.setdefault("rr_tp1", 0.0)
    d.setdefault("rr_tp2", 0.0)
    d.setdefault("reasons", [])
    d.setdefault("warnings", [])
    d.setdefault("indicators", {})
    d["close_price"] = meta.get("close_price")
    d["tp1_hit"] = bool(meta.get("tp1_hit", d["tp1_hit"]))
    return d


async def _get_signal_legacy(signal_id: int) -> dict[str, Any] | None:
    """Look up one signal by ROW ID (legacy get_signal semantics) as a legacy dict."""
    async with session_scope() as session:
        result = await session.execute(select(Signal).where(Signal.id == signal_id))
        sig = result.scalar_one_or_none()
        return _legacy_shape(sig) if sig else None


async def _find_open_by_ticket(ticket: str) -> dict[str, Any] | None:
    """Open signal linked to an EA ticket (legacy find_open_signal_by_ticket)."""
    async with session_scope() as session:
        result = await session.execute(
            select(Signal)
            .where(Signal.ticket == ticket, Signal.status.in_(("OPEN", "TP1_HIT")))
            .order_by(Signal.id.desc())
            .limit(1)
        )
        sig = result.scalars().first()
        return _legacy_shape(sig) if sig else None


async def _list_signals_legacy(
    symbol: str | None,
    source: str | None,
    status: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    async with session_scope() as session:
        query = select(Signal)
        if symbol:
            query = query.where(Signal.symbol == symbol.strip().upper())
        if source and source.upper() != "ALL":
            query = query.where(func.upper(Signal.source) == source.strip().upper())
        if status and status.upper() != "ALL":
            query = query.where(func.upper(Signal.status) == status.strip().upper())
        query = query.where(~Signal.ticket.like("SIM-%"))
        query = query.order_by(Signal.created_at.desc(), Signal.id.desc()).limit(limit)
        result = await session.execute(query)
        return [_legacy_shape(s) for s in result.scalars().all()]


async def _legacy_track_record(source: str | None = None) -> dict[str, Any]:
    """Ported verbatim from the legacy compute_track_record, over the new async DB."""
    async with session_scope() as session:
        query = select(Signal).where(~Signal.status.in_(("OPEN", "TP1_HIT", "WAIT")))
        if source and source != "ALL":
            query = query.where(Signal.source == source)
        query = query.order_by(Signal.id.asc())
        closed_rows = (await session.execute(query)).scalars().all()
        open_count = int(
            (
                await session.execute(
                    select(func.count()).select_from(Signal).where(Signal.status.in_(("OPEN", "TP1_HIT")))
                )
            ).scalar()
            or 0
        )

    total_closed = len(closed_rows)
    wins = 0
    losses = 0
    breakevens = 0
    gross_win_r = 0.0
    gross_loss_r = 0.0
    total_r = 0.0
    best_streak = 0
    cur_streak = 0
    equity_curve: list[dict[str, Any]] = []
    by_symbol: dict[str, dict[str, Any]] = {}
    by_source: dict[str, dict[str, Any]] = {}
    by_kh_hour: dict[str, dict[str, Any]] = {}

    for row in closed_rows:
        r_val = float(row.grade_r or 0.0)
        total_r += r_val
        if r_val > 0.05:
            wins += 1
            gross_win_r += r_val
            cur_streak = cur_streak + 1 if cur_streak >= 0 else 1
            best_streak = max(best_streak, cur_streak)
        elif r_val < -0.05:
            losses += 1
            gross_loss_r += abs(r_val)
            cur_streak = cur_streak - 1 if cur_streak <= 0 else -1
        else:
            breakevens += 1

        opened_at = row.created_at.isoformat() if row.created_at else ""
        closed_at = row.closed_at.isoformat() if row.closed_at else None
        equity_curve.append(
            {
                "id": row.id,
                "symbol": row.symbol,
                "date": (closed_at or opened_at)[:16],
                "r": round(r_val, 2),
                "cum_r": round(total_r, 2),
            }
        )

        sb = by_symbol.setdefault(row.symbol, {"symbol": row.symbol, "trades": 0, "wins": 0, "total_r": 0.0})
        sb["trades"] += 1
        sb["wins"] += 1 if r_val > 0.05 else 0
        sb["total_r"] = round(sb["total_r"] + r_val, 2)

        sc = by_source.setdefault(row.source, {"source": row.source, "trades": 0, "wins": 0, "total_r": 0.0})
        sc["trades"] += 1
        sc["wins"] += 1 if r_val > 0.05 else 0
        sc["total_r"] = round(sc["total_r"] + r_val, 2)

        # Cambodia Hour bucket (GMT+7)
        try:
            dt_kh = datetime.fromisoformat(opened_at).astimezone(KH_TZ)
            h = dt_kh.hour
            if 1 <= h < 7:
                bucket = "01:00–07:00 (Late NY)"
            elif 7 <= h < 12:
                bucket = "07:00–12:00 (Asia)"
            elif 12 <= h < 18:
                bucket = "12:00–18:00 (London)"
            else:
                bucket = "18:00–01:00 (New York)"
        except Exception:
            bucket = "Other"
        hb = by_kh_hour.setdefault(bucket, {"bucket": bucket, "trades": 0, "wins": 0, "total_r": 0.0})
        hb["trades"] += 1
        hb["wins"] += 1 if r_val > 0.05 else 0
        hb["total_r"] = round(hb["total_r"] + r_val, 2)

    for grp in (by_symbol, by_source, by_kh_hour):
        for item in grp.values():
            item["win_rate"] = round((item["wins"] / item["trades"]) * 100, 1) if item["trades"] else 0.0

    win_rate = round((wins / total_closed) * 100, 1) if total_closed else 0.0
    avg_r = round(total_r / total_closed, 2) if total_closed else 0.0
    if gross_loss_r > 0:
        profit_factor = round(gross_win_r / gross_loss_r, 2)
    elif gross_win_r > 0:
        profit_factor = 9.99
    else:
        profit_factor = 0.0

    return {
        "total_closed": total_closed,
        "open_count": open_count,
        "wins": wins,
        "losses": losses,
        "breakevens": breakevens,
        "win_rate": win_rate,
        "total_r": round(total_r, 2),
        "avg_r": avg_r,
        "profit_factor": profit_factor,
        "best_streak": best_streak,
        "current_streak": cur_streak,
        "excluded_trades": 0,  # Zero hidden/deleted losses — 100% honest ledger
        "by_symbol": sorted(by_symbol.values(), key=lambda x: x["trades"], reverse=True),
        "by_source": sorted(by_source.values(), key=lambda x: x["trades"], reverse=True),
        "by_kh_hour": list(by_kh_hour.values()),
        "equity_curve": equity_curve[-50:],
    }


def _settings_status() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "gemini_configured": bool(cfg.gemini_api_key),
        "gemini_model": cfg.gemini_model,
        "telegram_configured": is_telegram_configured(),
        "telegram_chat_id": cfg.telegram_chat_id or None,
        "oanda_configured": bool(cfg.oanda_api_key),
        "oanda_account_id": cfg.oanda_account_id or None,
        "webhook_secret_configured": bool(cfg.webhook_secret),
        "webhook_secret_masked": f"****{cfg.webhook_secret[-4:]}" if len(cfg.webhook_secret) >= 4 else "****",
        "auto_grader_interval_sec": cfg.auto_grader_interval_sec,
    }


def _check_webhook_secret(secret: str | None) -> None:
    """Strict legacy check: 401 when the secret is unset OR does not match."""
    cfg = get_settings()
    if not cfg.webhook_secret or not hmac.compare_digest(secret or "", cfg.webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")


# ============================================================================
# Health / auto-scanner
# ============================================================================


@router.get("/health")
async def health() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "status": "ok",
        "ai_mode": f"Gemini ({cfg.gemini_model})" if cfg.gemini_api_key else "Smart Rule Engine (SMC + Triple-TF)",
        "gemini_configured": bool(cfg.gemini_api_key),
        "telegram_configured": is_telegram_configured(),
        "oanda_configured": bool(cfg.oanda_api_key),
        "auto_scanner": get_auto_scanner_status(),
        "symbols": list(SUPPORTED_SYMBOLS.keys()),
    }


@router.get("/auto-scanner/status")
async def api_auto_scanner_status() -> dict[str, Any]:
    return get_auto_scanner_status()


@router.post("/auto-scanner/toggle")
async def api_auto_scanner_toggle(payload: dict[str, Any]) -> dict[str, Any]:
    return configure_auto_scanner(
        enabled=payload.get("enabled"),
        interval_sec=payload.get("interval_sec"),
        symbols=payload.get("symbols"),
    )


@router.post("/auto-scanner/run-now")
async def api_auto_scanner_run_now() -> dict[str, Any]:
    return await run_auto_scan_once()


# ============================================================================
# Market data
# ============================================================================


@router.get("/ticker")
async def get_ticker() -> dict[str, Any]:
    items = await fetch_all_tickers()
    return {"items": items, "updated_at": utc_now_iso()}


@router.get("/price")
async def get_single_price(symbol: str = Query(default="XAUUSD")) -> dict[str, Any]:
    price, source = await fetch_live_price(symbol)
    if price is None:
        raise HTTPException(status_code=502, detail=f"Live price unavailable for {symbol}")
    return {"symbol": symbol.upper(), "price": price, "source": source, "ts": utc_now_iso()}


@router.get("/candles")
async def get_candles(
    symbol: str = Query(default="XAUUSD"),
    timeframe: str = Query(default="15m"),
    limit: int = Query(default=120, ge=30, le=300),
) -> dict[str, Any]:
    sym = symbol.upper().strip()
    if timeframe not in ("5m", "15m", "1h", "4h"):
        timeframe = "15m"
    try:
        raw, data_source = await fetch_candles(sym, timeframe, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to load candles for {sym}: {exc}") from exc

    candles: list[dict[str, Any]] = []
    for c in raw:
        t = c["time"]
        if isinstance(t, (int, float)):
            ts = int(t // 1000) if t > 10_000_000_000 else int(t)
        else:
            try:
                ts = int(datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp())
            except Exception:
                continue
        # Shift +7h so TradingView chart axis displays Cambodia Time (GMT+7) cleanly
        candles.append(
            {
                "time": ts + 7 * 3600,
                "open": c["open"],
                "high": c["high"],
                "low": c["low"],
                "close": c["close"],
            }
        )
    return {"symbol": sym, "timeframe": timeframe, "data_source": data_source, "candles": candles}


@router.get("/pulse")
async def get_market_pulse(timeframe: str = Query(default="15m")) -> dict[str, Any]:
    if timeframe not in ("5m", "15m", "1h", "4h"):
        timeframe = "15m"
    htf = HTF_MAP.get(timeframe, "1h")

    async def build_card(sym: str, meta: dict[str, Any]) -> dict[str, Any]:
        try:
            candles, data_source = await fetch_candles(sym, timeframe, limit=200)
            htf_candles, _ = await fetch_candles(sym, htf, limit=120)
            ind = compute_indicators(candles, htf_candles)
            return {
                "symbol": sym,
                "label": meta["label"],
                "category": meta["category"],
                "timeframe": timeframe,
                "data_source": data_source,
                "price": ind["price"],
                "bias": ind["bias"],
                "htf_bias": ind["htf_bias"],
                "agreement": ind["agreement"],
                "regime": ind["regime"],
                "rsi14": ind["rsi14"],
                "adx14": ind["adx14"],
                "atr14": ind["atr14"],
                "ema20": ind["ema20"],
                "ema50": ind["ema50"],
                "swing_high": ind["swing_high"],
                "swing_low": ind["swing_low"],
                "sweep": ind["sweep"],
                "fvg": ind["fvg"],
                "session_kh": ind["session_kh"],
            }
        except Exception as exc:
            return {
                "symbol": sym,
                "label": meta["label"],
                "category": meta["category"],
                "error": str(exc),
            }

    cards = await asyncio.gather(*(build_card(s, m) for s, m in SUPPORTED_SYMBOLS.items()))
    return {"timeframe": timeframe, "updated_at": utc_now_iso(), "cards": list(cards)}


@router.get("/news")
async def get_news() -> dict[str, Any]:
    return await fetch_macro_news()


@router.get("/ea-engine")
async def get_ea_engine_status(symbol: str = Query(default="XAUUSD")) -> dict[str, Any]:
    """Evaluate active VPS v8 MT5 EA strategies (SMC v8, Active Scalper v8) on live candles."""
    sym = symbol.upper().strip()
    try:
        (m5, src5), (m15, _), (h1, _) = await asyncio.gather(
            fetch_candles(sym, "5m", limit=180),
            fetch_candles(sym, "15m", limit=180),
            fetch_candles(sym, "1h", limit=140),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to load multi-TF candles for {sym}: {exc}") from exc

    live_price = m5[-1]["close"]
    news_data = await fetch_macro_news()
    return evaluate_all_three_eas(sym, m5, m15, h1, live_price, src5, news_data.get("events", []))


# ============================================================================
# Scan
# ============================================================================


@router.post("/scan")
async def run_ai_scan(req: ScanRequest) -> dict[str, Any]:
    sym = req.symbol.upper().strip()
    htf = HTF_MAP.get(req.timeframe, "1h")
    try:
        candles, data_source = await fetch_candles(sym, req.timeframe, limit=220)
        htf_candles, _ = await fetch_candles(sym, htf, limit=120)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch live candles for {sym}: {exc}") from exc

    ind = compute_indicators(candles, htf_candles)
    news_data = await fetch_macro_news()
    ea_matrix = None

    if req.strategy == "ea_3bot":
        try:
            (m5, src5), (m15, _), (h1, _) = await asyncio.gather(
                fetch_candles(sym, "5m", limit=180),
                fetch_candles(sym, "15m", limit=180),
                fetch_candles(sym, "1h", limit=140),
            )
            ea_matrix = evaluate_all_three_eas(sym, m5, m15, h1, m5[-1]["close"], src5, news_data.get("events", []))
        except Exception:
            ea_matrix = None

    if req.strategy == "ea_3bot" and ea_matrix:
        winner = ea_matrix.get("winner")
        if winner:
            passed_reasons = [c["label"] for c in winner["checks"] if c["ok"]]
            source_name = winner["bot"]
            direction = winner["signal"]
            plan = {
                "direction": direction,
                "entry_price": winner["entry_price"],
                "stop_loss": winner["stop_loss"],
                "tp1": winner["tp1"],
                "tp2": winner["tp2"],
                "rr_tp1": winner["rr_tp1"],
                "rr_tp2": winner["rr_tp2"],
                "confidence": winner["score"],
                "engine_mode": f"2-EA v8 Engine ({winner['bot']})",
                "summary_en": (
                    f"{winner['bot']} triggered {direction} on {sym} "
                    f"({ea_matrix['consensus']}, R:R 1:{winner['rr_tp1']} / 1:{winner['rr_tp2']})."
                ),
                "summary_kh": (
                    f"យុទ្ធសាស្ត្រ {winner['bot']} បានចេញសញ្ញា {direction} លើ {sym} "
                    f"({ea_matrix['consensus']}, R:R 1:{winner['rr_tp1']} / 1:{winner['rr_tp2']})។"
                ),
                "reasons": passed_reasons[:4],
                "warnings": [c["label"] for c in winner["checks"] if not c["ok"]][:3],
            }
        else:
            best = max(ea_matrix["bots"], key=lambda b: b["score"])
            missing = [f"{b['bot']}: {b['state']}" for b in ea_matrix["bots"]]
            source_name = "2-EA_v8_Desk"
            plan = {
                "direction": "WAIT",
                "entry_price": best["entry_price"],
                "stop_loss": best["stop_loss"],
                "tp1": best["tp1"],
                "tp2": best["tp2"],
                "rr_tp1": best["rr_tp1"],
                "rr_tp2": best["rr_tp2"],
                "confidence": best["score"],
                "engine_mode": "2-EA v8 Strict Filter (SMC v8 · Scalper v8)",
                "summary_en": (
                    f"Both VPS v8 EA strategies are strictly WAIT on {sym}. "
                    f"Closest: {best['bot']} ({best['score']}% — {best['state']})."
                ),
                "summary_kh": (
                    f"យុទ្ធសាស្ត្រ EA v8 ទាំង ២ កំពុងរង់ចាំ (WAIT) លើ {sym} — "
                    f"ជិតបំផុតគឺ {best['bot']} ({best['score']}% · {best['state']})។"
                ),
                "reasons": [c["label"] for c in best["checks"] if c["ok"]][:4],
                "warnings": missing,
            }
    else:
        source_name = "AI_Scanner"
        plan = await analyze_market_setup(sym, req.timeframe, ind, news_data.get("events", []))

    record_payload = {
        "symbol": sym,
        "timeframe": req.timeframe,
        "source": source_name,
        "engine_mode": plan["engine_mode"],
        "data_source": data_source,
        "direction": plan["direction"],
        "entry_price": plan["entry_price"],
        "stop_loss": plan["stop_loss"],
        "tp1": plan["tp1"],
        "tp2": plan["tp2"],
        "rr_tp1": plan["rr_tp1"],
        "rr_tp2": plan["rr_tp2"],
        "confidence": plan["confidence"],
        "regime": ind["regime"],
        "session_kh": ind["session_kh"],
        "summary_en": plan["summary_en"],
        "summary_kh": plan["summary_kh"],
        "reasons": plan["reasons"],
        "warnings": plan["warnings"],
        "indicators": ind,
        "status": "WAIT" if plan["direction"] == "WAIT" else "OPEN",
    }

    saved = (
        await insert_signal(record_payload)
        if req.save_signal
        else {**record_payload, "id": 0, "opened_at": utc_now_iso(), "tp1_hit": False}
    )

    telegram_res = {"sent": False, "reason": "Skipped"}
    if req.notify_telegram and saved["direction"] != "WAIT":
        telegram_res = await notify_new_signal(saved)

    return {"signal": saved, "ea_matrix": ea_matrix, "telegram": telegram_res}


# ============================================================================
# Signals
# ============================================================================


@router.get("/signals")
async def api_list_signals(
    symbol: str | None = None,
    source: str | None = None,
    status: str | None = None,
    limit: int = Query(default=60, ge=1, le=200),
) -> dict[str, Any]:
    return {"signals": await _list_signals_legacy(symbol=symbol, source=source, status=status, limit=limit)}


@router.post("/signals/grade-now")
async def api_grade_now() -> dict[str, Any]:
    count = await grade_open_signals_once()
    return {"graded_count": count, "checked_at": utc_now_iso()}


@router.post("/signals/{signal_id}/close")
async def api_close_signal(signal_id: int, req: CloseSignalRequest) -> dict[str, Any]:
    sig = await _get_signal_legacy(signal_id)
    if not sig:
        raise HTTPException(status_code=404, detail="Signal not found")

    entry = float(sig["entry_price"])
    sl = float(sig["stop_loss"])
    risk = abs(entry - sl) or 1.0
    direction = sig["direction"]

    close_price = req.close_price
    if close_price is None:
        if req.status == "TP1_HIT":
            close_price = float(sig["tp1"])
        elif req.status == "TP2_HIT":
            close_price = float(sig["tp2"]) if sig.get("tp2") is not None else entry
        elif req.status == "SL_HIT":
            close_price = sl
        else:
            close_price = entry

    if req.status == "CANCELLED":
        result_r = 0.0
    elif direction == "BUY":
        result_r = round((close_price - entry) / risk, 2)
    else:
        result_r = round((entry - close_price) / risk, 2)

    updated = await update_signal_outcome(
        signal_id,
        status=req.status,
        tp1_hit=True if req.status in ("TP1_HIT", "TP2_HIT") else sig["tp1_hit"],
        close_price=close_price,
        result_r=result_r,
        outcome_note=req.note or f"Marked {req.status} manually.",
        closed_at=None if req.status == "TP1_HIT" else utc_now_iso(),
    )
    if updated:
        await notify_signal_outcome(updated)
    full = await _get_signal_legacy(signal_id)
    return {"signal": full}


@router.post("/signals/{signal_id}/notify")
async def api_resend_telegram(signal_id: int) -> dict[str, Any]:
    sig = await _get_signal_legacy(signal_id)
    if not sig:
        raise HTTPException(status_code=404, detail="Signal not found")
    res = await notify_new_signal(sig)
    return {"telegram": res}


@router.get("/track-record")
async def api_track_record(source: str | None = None) -> dict[str, Any]:
    return await _legacy_track_record(source=source)


# ============================================================================
# MT5 bridge webhooks (compiled EA v1.10 — contract frozen)
# ============================================================================


@router.post("/mt5-feed")
async def receive_mt5_feed(payload: MT5FeedPayload) -> dict[str, Any]:
    """Receive 0-delay live Bid/Ask ticks and exact OHLCV candles from Exness MT5 Bridge."""
    _check_webhook_secret(payload.secret)
    candles_dicts = [c.model_dump() for c in payload.candles] if payload.candles else None
    res = await ingest_mt5_feed(
        raw_symbol=payload.symbol,
        broker=payload.broker,
        bid=payload.bid,
        ask=payload.ask,
        timeframe=payload.timeframe,
        candles=candles_dicts,
    )
    event_bus.publish(
        "tick",
        {
            "symbol": res["symbol"],
            "bid": payload.bid,
            "ask": payload.ask,
            "mid": res["mid"],
            "broker": payload.broker,
        },
    )
    account_risk = None
    if payload.equity is not None or payload.balance is not None:
        account_risk = update_account_snapshot(
            broker=payload.broker,
            balance=payload.balance,
            equity=payload.equity,
            floating_pnl=payload.floating_pnl,
            daily_pnl=payload.daily_pnl,
            margin_level=payload.margin_level,
        )
        event_bus.publish("account_risk", account_risk)
        dd_alert_level = pop_pending_dd_alert()
        if dd_alert_level:
            event_bus.publish("dd_alert", {"level": dd_alert_level, **account_risk})
            await notify_daily_dd_guard(account_risk, dd_alert_level)
    return {"ok": True, **res, **({"account_risk": account_risk} if account_risk else {})}


@router.post("/ea-webhook")
async def ea_webhook(payload: EAWebhookPayload) -> dict[str, Any]:
    """Receive real-time OPEN / PARTIAL / CLOSE events from MT5 EAs (SMC v8, Scalper v8; plus legacy v6/v3)."""
    _check_webhook_secret(payload.secret)

    sym = normalize_mt5_symbol(payload.symbol)

    if payload.event in ("PARTIAL", "CLOSE") and payload.ticket:
        existing = await _find_open_by_ticket(payload.ticket)
        if existing:
            entry = float(existing["entry_price"])
            sl = float(existing["stop_loss"])
            risk = abs(entry - sl) or 1.0
            close_p = payload.close_price or entry
            if payload.result_r is not None:
                r_val = round(payload.result_r, 2)
            elif existing["direction"] == "BUY":
                r_val = round((close_p - entry) / risk, 2)
            else:
                r_val = round((entry - close_p) / risk, 2)

            if payload.event == "PARTIAL":
                status = "TP1_HIT"
                closed_at = None
            elif r_val > 0.15:
                status = "TP2_HIT"
                closed_at = utc_now_iso()
            elif r_val < -0.15:
                status = "SL_HIT"
                closed_at = utc_now_iso()
            else:
                status = "BREAKEVEN"
                closed_at = utc_now_iso()

            updated = await update_signal_outcome(
                existing["id"],
                status=status,
                tp1_hit=True if payload.event == "PARTIAL" or r_val > 0.15 else existing["tp1_hit"],
                close_price=close_p,
                result_r=r_val,
                outcome_note=payload.comment or f"Synced from MT5 {payload.bot_name} ({payload.event}).",
                closed_at=closed_at,
            )
            if updated:
                event_bus.publish("signal_outcome", updated)
                await notify_signal_outcome(updated)
            full = await _get_signal_legacy(existing["id"])
            return {"status": "updated", "signal": full}

    # OPEN event -> compute TP1/TP2 fallback if EA only provided one target
    risk = abs(payload.entry_price - payload.stop_loss) or 1.0
    if payload.direction == "BUY":
        tp1 = payload.tp1 if payload.tp1 else round(payload.entry_price + risk * 1.5, 2)
        tp2 = payload.tp2 if payload.tp2 else round(payload.entry_price + risk * 3.0, 2)
    else:
        tp1 = payload.tp1 if payload.tp1 else round(payload.entry_price - risk * 1.5, 2)
        tp2 = payload.tp2 if payload.tp2 else round(payload.entry_price - risk * 3.0, 2)

    ind = None
    data_source = "MT5 Live Broker Feed"
    try:
        candles, _ = await fetch_candles(sym, "15m", limit=180)
        htf_candles, _ = await fetch_candles(sym, "1h", limit=100)
        ind = compute_indicators(candles, htf_candles)
    except Exception:
        ind = None

    if payload.run_ai_review:
        review = await review_ea_signal(
            bot_name=payload.bot_name,
            symbol=sym,
            timeframe=payload.timeframe,
            direction=payload.direction,
            entry=payload.entry_price,
            sl=payload.stop_loss,
            tp1=tp1,
            tp2=tp2,
            ind=ind,
        )
    else:
        review = {
            "engine_mode": "MT5 Direct (AI Review Disabled)",
            "confidence": 70,
            "summary_en": f"{payload.bot_name} {payload.direction} {sym} synced from MT5 (AI review skipped).",
            "summary_kh": f"សញ្ញា {payload.bot_name} ({payload.direction} {sym}) ពី MT5 (មិនប្រើ AI review)។",
            "reasons": [payload.comment] if payload.comment else [f"Synced directly from {payload.bot_name}."],
            "warnings": [],
        }

    saved = await insert_signal(
        {
            "symbol": sym,
            "timeframe": payload.timeframe,
            "source": payload.bot_name,
            "engine_mode": review["engine_mode"],
            "data_source": data_source,
            "direction": payload.direction,
            "entry_price": payload.entry_price,
            "stop_loss": payload.stop_loss,
            "tp1": tp1,
            "tp2": tp2,
            "rr_tp1": round(abs(tp1 - payload.entry_price) / risk, 2),
            "rr_tp2": round(abs(tp2 - payload.entry_price) / risk, 2),
            "confidence": review["confidence"],
            "regime": ind["regime"] if ind else "MT5 Execution",
            "session_kh": ind["session_kh"] if ind else "Cambodia GMT+7",
            "summary_en": review["summary_en"],
            "summary_kh": review["summary_kh"],
            "reasons": review["reasons"],
            "warnings": review["warnings"],
            "indicators": ind or {},
            "status": "OPEN",
            "ticket": payload.ticket,
            "ea_ticket": payload.ticket,
        }
    )
    event_bus.publish("signal_new", saved)
    tg = await notify_new_signal(saved)
    return {"status": "created", "signal": saved, "telegram": tg}


# ============================================================================
# Settings / Telegram
# ============================================================================


@router.get("/settings")
async def get_settings_status() -> dict[str, Any]:
    return _settings_status()


@router.post("/settings")
async def save_settings(req: SettingsUpdateRequest) -> dict[str, Any]:
    updates: dict[str, str] = {}
    if req.gemini_api_key is not None and req.gemini_api_key != "":
        updates["GEMINI_API_KEY"] = req.gemini_api_key.strip()
    if req.gemini_model is not None and req.gemini_model != "":
        updates["GEMINI_MODEL"] = req.gemini_model.strip()
    if req.telegram_bot_token is not None and req.telegram_bot_token != "":
        updates["TELEGRAM_BOT_TOKEN"] = req.telegram_bot_token.strip()
    if req.telegram_chat_id is not None:
        updates["TELEGRAM_CHAT_ID"] = req.telegram_chat_id.strip()
    if req.webhook_secret is not None and req.webhook_secret != "":
        updates["WEBHOOK_SECRET"] = req.webhook_secret.strip()
    if req.oanda_api_key is not None and req.oanda_api_key != "":
        updates["OANDA_API_KEY"] = req.oanda_api_key.strip()
    if req.oanda_account_id is not None:
        updates["OANDA_ACCOUNT_ID"] = req.oanda_account_id.strip()

    if updates:
        # update_env_values is synchronous — never await it.
        update_env_values(updates)
    return {"saved": True, "settings": _settings_status()}


@router.post("/telegram/test")
async def test_telegram() -> dict[str, Any]:
    res = await send_telegram_message(
        "🤖 <b>AI Signal Desk Connected!</b>\nប្រព័ន្ធ Telegram Alert របស់អ្នកដំណើរការជោគជ័យ 100%។"
    )
    return res


@router.get("/sessions")
async def get_sessions() -> dict[str, Any]:
    """Return DST-aware trading session & killzone windows in Cambodia (GMT+7) time."""
    return get_session_windows()


@router.get("/account/risk")
async def api_account_risk() -> dict[str, Any]:
    """Return live MT5 account equity and 2.5% daily drawdown guard status."""
    return get_account_risk_status()


@router.get("/stream")
async def api_event_stream() -> StreamingResponse:
    """Server-Sent Events stream for real-time ticks, signals, outcomes, and account risk."""
    return StreamingResponse(
        event_bus.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
