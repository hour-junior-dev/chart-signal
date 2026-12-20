from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any

from app.database import get_open_signals, insert_signal, list_signals, utc_now_iso
from app.services.ea_strategies import evaluate_all_three_eas
from app.services.indicators import compute_indicators
from app.services.market_data import SUPPORTED_SYMBOLS, fetch_candles
from app.services.news_calendar import fetch_macro_news

logger = logging.getLogger("marketdesk.auto_scanner")

# Runtime state (in-memory; defaults ON for XAUUSD every 5 minutes, Telegram OFF)
_state: dict[str, Any] = {
    "enabled": True,
    "interval_sec": 300,
    "symbols": ["XAUUSD"],
    "notify_telegram": False,
    "running": False,
    "scans_count": 0,
    "signals_saved": 0,
    "last_run_at": None,
    "last_run_ts": 0.0,
    "last_consensus": "WAIT",
    "last_bots": [],
    "last_error": None,
}

_COOLDOWN_SEC = 30 * 60  # 30 minutes anti-duplicate cooldown per symbol+direction


def get_auto_scanner_status() -> dict[str, Any]:
    now = time.time()
    next_in = 0
    if _state["enabled"] and _state["last_run_ts"] > 0:
        next_in = max(0, int(_state["interval_sec"] - (now - _state["last_run_ts"])))
    return {
        "enabled": _state["enabled"],
        "interval_sec": _state["interval_sec"],
        "symbols": list(_state["symbols"]),
        "notify_telegram": _state["notify_telegram"],
        "running": _state["running"],
        "scans_count": _state["scans_count"],
        "signals_saved": _state["signals_saved"],
        "last_run_at": _state["last_run_at"],
        "next_run_in_sec": next_in,
        "last_consensus": _state["last_consensus"],
        "last_bots": _state["last_bots"],
        "last_error": _state["last_error"],
    }


def configure_auto_scanner(
    enabled: bool | None = None,
    interval_sec: int | None = None,
    symbols: list[str] | None = None,
) -> dict[str, Any]:
    if enabled is not None:
        _state["enabled"] = bool(enabled)
    if interval_sec is not None:
        _state["interval_sec"] = max(60, min(3600, int(interval_sec)))
    if symbols is not None:
        valid = [s.upper() for s in symbols if s.upper() in SUPPORTED_SYMBOLS]
        if valid:
            _state["symbols"] = valid
    return get_auto_scanner_status()


async def _is_duplicate_signal(symbol: str, direction: str, source: str) -> bool:
    """Prevent duplicate auto-scanned entries if already OPEN or fired within 30m."""
    open_sigs = await get_open_signals()
    for s in open_sigs:
        if s["symbol"] == symbol and s["direction"] == direction and s["source"] == source:
            return True

    recent = await list_signals(symbol=symbol, limit=10)
    now = datetime.now(UTC)
    for s in recent:
        if s["direction"] != direction or s["status"] == "WAIT":
            continue
        opened_str = s.get("opened_at") or ""
        try:
            opened_dt = datetime.fromisoformat(opened_str.replace("Z", "+00:00"))
            if (now - opened_dt).total_seconds() < _COOLDOWN_SEC:
                return True
        except Exception:
            continue
    return False


async def run_auto_scan_once() -> dict[str, Any]:
    """Execute one 2-EA v8 scan pass across configured symbols without Telegram notifications."""
    if _state["running"]:
        return {"skipped": True, "reason": "Scan already in progress", "status": get_auto_scanner_status()}

    _state["running"] = True
    _state["last_error"] = None
    saved_signals: list[dict[str, Any]] = []
    bot_summaries: list[dict[str, Any]] = []
    last_consensus = "WAIT"

    try:
        try:
            news_data = await fetch_macro_news()
            news_events = news_data.get("events", [])
        except Exception as exc:
            logger.warning("Auto-scanner news fetch failed: %s", exc)
            news_events = []

        for sym in list(_state["symbols"]):
            try:
                (m5_candles, data_source), (m15_candles, _), (h1_candles, _) = await asyncio.gather(
                    fetch_candles(sym, "5m", limit=220),
                    fetch_candles(sym, "15m", limit=180),
                    fetch_candles(sym, "1h", limit=140),
                )
                live_price = m5_candles[-1]["close"]

                ea_matrix = evaluate_all_three_eas(
                    sym,
                    m5_candles,
                    m15_candles,
                    h1_candles,
                    live_price,
                    data_source,
                    news_events,
                )
                last_consensus = ea_matrix.get("consensus", "WAIT")

                for b in ea_matrix.get("bots", []):
                    bot_summaries.append(
                        {
                            "symbol": sym,
                            "bot": b["bot"],
                            "signal": b["signal"],
                            "score": b["score"],
                            "state": b["state"],
                        }
                    )

                active_bots = [b for b in ea_matrix.get("bots", []) if b["signal"] in ("BUY", "SELL")]
                if not active_bots:
                    continue

                winner = max(active_bots, key=lambda b: b["score"])
                direction = winner["signal"]
                source_name = winner["bot"]

                if await _is_duplicate_signal(sym, direction, source_name):
                    logger.info("Auto-scanner skipped duplicate %s %s (%s)", direction, sym, source_name)
                    continue

                ind = compute_indicators(m15_candles, h1_candles)
                passed_reasons = [c["label"] for c in winner["checks"] if c["ok"]]
                record_payload = {
                    "symbol": sym,
                    "timeframe": "5m",
                    "source": source_name,
                    "engine_mode": f"Auto-Scan 5m ({source_name})",
                    "data_source": data_source,
                    "direction": direction,
                    "entry_price": winner["entry_price"],
                    "stop_loss": winner["stop_loss"],
                    "tp1": winner["tp1"],
                    "tp2": winner["tp2"],
                    "rr_tp1": winner["rr_tp1"],
                    "rr_tp2": winner["rr_tp2"],
                    "confidence": winner["score"],
                    "regime": ind["regime"],
                    "session_kh": ind["session_kh"],
                    "summary_en": (
                        f"Auto-Scan: {source_name} triggered {direction} on {sym} "
                        f"({last_consensus}, R:R 1:{winner['rr_tp1']} / 1:{winner['rr_tp2']})."
                    ),
                    "summary_kh": (
                        f"ស្កេនស្វ័យប្រវត្តិ៖ {source_name} បានរកឃើញសញ្ញា {direction} លើ {sym} "
                        f"({last_consensus}, R:R 1:{winner['rr_tp1']} / 1:{winner['rr_tp2']})។"
                    ),
                    "reasons": passed_reasons[:4],
                    "warnings": [c["label"] for c in winner["checks"] if not c["ok"]][:3],
                    "indicators": ind,
                    "status": "OPEN",
                }
                saved = await insert_signal(record_payload)
                saved_signals.append(saved)
                _state["signals_saved"] += 1
            except Exception as exc:
                logger.warning("Auto-scanner error on %s: %s", sym, exc)
                _state["last_error"] = f"{sym}: {type(exc).__name__}"

        _state["scans_count"] += 1
        _state["last_run_at"] = utc_now_iso()
        _state["last_run_ts"] = time.time()
        _state["last_consensus"] = last_consensus
        _state["last_bots"] = bot_summaries
        return {"saved_signals": saved_signals, "status": get_auto_scanner_status()}
    finally:
        _state["running"] = False


async def auto_scanner_loop(stop_event: asyncio.Event) -> None:
    """Background worker that runs 2-EA v8 Auto-Scan every 5 minutes when enabled."""
    # Small startup delay so FastAPI finishes booting first
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=6)
    except TimeoutError:
        pass
    else:
        return

    while not stop_event.is_set():
        if _state["enabled"]:
            try:
                await run_auto_scan_once()
            except Exception as exc:
                logger.warning("Auto-scanner loop error: %s", exc)
                _state["last_error"] = type(exc).__name__

        wait_sec = max(15, int(_state["interval_sec"])) if _state["enabled"] else 15
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=wait_sec)
        except TimeoutError:
            pass
