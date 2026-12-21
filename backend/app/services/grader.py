from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.config import settings
from app.database import get_archived_candles, get_open_signals, update_signal_outcome, utc_now_iso
from app.services.event_bus import event_bus
from app.services.market_data import fetch_candles, fetch_live_price
from app.services.telegram_service import notify_signal_outcome

BAR_SECONDS = 300
EXPIRE_SECONDS = 48 * 3600


def _is_real_ea_trade(sig: dict[str, Any]) -> bool:
    """Trades synced from MT5 are closed by the CLOSE webhook; SIM- tickets are dashboard tests."""
    ticket = sig.get("ea_ticket")
    return bool(ticket) and not str(ticket).startswith("SIM-")


def _bar_ts(c: dict[str, Any]) -> float | None:
    t = c.get("time")
    if isinstance(t, (int, float)):
        return t / 1000.0 if t > 10_000_000_000 else float(t)
    try:
        return datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _bars_after_entry(candles: list[dict[str, Any]], opened_ts: float) -> list[tuple[float, float]]:
    """(high, low) of every 5m bar that started after the signal opened.

    The bar that contains the open is skipped: its range may include prices from before entry.
    """
    out: list[tuple[float, float]] = []
    for c in candles:
        ts = _bar_ts(c)
        if ts is not None and ts >= opened_ts:
            out.append((float(c["high"]), float(c["low"])))
    return out


def merge_candles(archived: list[dict[str, Any]], live: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Archive fills the older gap; live bars win where both have the same timestamp."""
    by_ts: dict[float, dict[str, Any]] = {}
    for c in archived + live:
        ts = _bar_ts(c)
        if ts is not None:
            by_ts[ts] = c
    return [by_ts[k] for k in sorted(by_ts)]


def evaluate_path(sig: dict[str, Any], bars: list[tuple[float, float]]) -> dict[str, Any] | None:
    """Walk bars in order and return the outcome update for a signal, or None if nothing happened.

    A bar that touches both stop and target counts as stopped out first (conservative).
    Uses the 40%/60% partial-close model (same as the EA):
    - After TP1, 40% is booked at TP1 and the runner stop moves to entry (BE -> 0.4 * r_tp1).
    - Reaching TP2 books 40% at TP1 + 60% at TP2 (0.4 * r_tp1 + 0.6 * r_tp2).
    - Seeds `tp1_hit` from `sig` so runners >25h never lose TP1 state if older bars roll off.
    """
    direction = sig["direction"]
    entry = float(sig["entry_price"])
    sl = float(sig["stop_loss"])
    tp1 = float(sig["tp1"])
    tp2_raw = sig.get("tp2")
    if tp2_raw is None:
        # No final target to grade against; leave the signal for manual/EA close.
        return None
    tp2 = float(tp2_raw)
    risk = abs(entry - sl) or 1.0
    sign = 1.0 if direction == "BUY" else -1.0

    def r_of(price: float) -> float:
        return round(sign * (price - entry) / risk, 2)

    tp1_hit = bool(sig.get("tp1_hit")) or sig.get("status") == "TP1_HIT"
    mfe_r = max(0.0, float(sig.get("max_favorable_r") or 0.0))
    mae_r = max(0.0, float(sig.get("max_adverse_r") or 0.0))

    for high, low in bars:
        stop = entry if tp1_hit else sl
        worst, best = (low, high) if sign > 0 else (high, low)

        mfe_r = max(mfe_r, 0.0, r_of(best))
        mae_r = max(mae_r, 0.0, -r_of(worst))

        if sign * (worst - stop) <= 0:
            if tp1_hit:
                return {
                    "status": "BREAKEVEN",
                    "tp1_hit": True,
                    "close_price": entry,
                    "result_r": round(0.4 * r_of(tp1), 2),
                    "max_favorable_r": round(mfe_r, 2),
                    "max_adverse_r": round(mae_r, 2),
                    "outcome_note": "Auto-graded: TP1 booked earlier; runner closed near BE.",
                    "closed": True,
                }
            return {
                "status": "SL_HIT",
                "tp1_hit": False,
                "close_price": sl,
                "result_r": -1.0,
                "max_favorable_r": round(mfe_r, 2),
                "max_adverse_r": round(mae_r, 2),
                "outcome_note": "Auto-graded: Stop Loss hit.",
                "closed": True,
            }
        if sign * (best - tp2) >= 0:
            weighted_r = round(0.4 * r_of(tp1) + 0.6 * r_of(tp2), 2)
            return {
                "status": "TP2_HIT",
                "tp1_hit": True,
                "close_price": tp2,
                "result_r": weighted_r,
                "max_favorable_r": round(mfe_r, 2),
                "max_adverse_r": round(mae_r, 2),
                "outcome_note": "Auto-graded: Full runner TP2 reached (40% TP1 + 60% TP2).",
                "closed": True,
            }
        if not tp1_hit and sign * (best - tp1) >= 0:
            tp1_hit = True

    if tp1_hit:
        return {
            "status": "TP1_HIT",
            "tp1_hit": True,
            "close_price": None,
            "result_r": r_of(tp1),
            "max_favorable_r": round(mfe_r, 2),
            "max_adverse_r": round(mae_r, 2),
            "outcome_note": "Auto-graded: TP1 reached — move Stop Loss to Breakeven.",
            "closed": False,
        }
    return None


async def grade_open_signals_once() -> int:
    """Grade OPEN / TP1_HIT signals using every 5m candle high/low since they opened."""
    open_signals = [s for s in await get_open_signals() if not _is_real_ea_trade(s)]
    if not open_signals:
        return 0

    symbols = sorted({s["symbol"] for s in open_signals})
    candles: dict[str, list[dict[str, Any]]] = {}
    prices: dict[str, float] = {}
    oldest_open = min((datetime.fromisoformat(s["opened_at"]).timestamp() for s in open_signals), default=0.0)
    for sym in symbols:
        try:
            live, _ = await fetch_candles(sym, "5m", limit=300)
        except Exception:
            live = []
        archived = await get_archived_candles(sym, "5m", oldest_open - BAR_SECONDS)
        candles[sym] = merge_candles(archived, live)
        price, _ = await fetch_live_price(sym)
        if price is not None:
            prices[sym] = price

    now = datetime.now(UTC)
    updated_count = 0
    for sig in open_signals:
        sym = sig["symbol"]
        try:
            opened_dt = datetime.fromisoformat(sig["opened_at"])
        except Exception:
            continue
        if opened_dt.tzinfo is None:
            opened_dt = opened_dt.replace(tzinfo=UTC)

        bars = _bars_after_entry(candles.get(sym, []), opened_dt.timestamp())
        price = prices.get(sym)
        if price is not None:
            # Live tick covers the gap before the next bar closes and the skipped opening bar.
            bars.append((price, price))

        outcome = evaluate_path(sig, bars)
        updated = None
        if outcome:
            already = sig["status"] == outcome["status"] and sig["tp1_hit"] == outcome["tp1_hit"]
            if not already:
                updated = await update_signal_outcome(
                    sig["id"],
                    status=outcome["status"],
                    tp1_hit=outcome["tp1_hit"],
                    close_price=outcome["close_price"],
                    result_r=outcome["result_r"],
                    max_favorable_r=outcome.get("max_favorable_r"),
                    max_adverse_r=outcome.get("max_adverse_r"),
                    outcome_note=outcome["outcome_note"],
                    closed_at=utc_now_iso() if outcome["closed"] else None,
                )
            if outcome["closed"]:
                if updated:
                    updated_count += 1
                    event_bus.publish("signal_outcome", updated)
                    await notify_signal_outcome(updated)
                continue
            if updated:
                updated_count += 1
                event_bus.publish("signal_outcome", updated)
                await notify_signal_outcome(updated)

        # Auto-expire stale signals after 48 hours if still untouched
        if (now - opened_dt).total_seconds() > EXPIRE_SECONDS:
            had_tp1 = (
                bool(sig.get("tp1_hit")) or sig.get("status") == "TP1_HIT" or bool(outcome and outcome.get("tp1_hit"))
            )
            if had_tp1:
                entry = float(sig["entry_price"])
                sl = float(sig["stop_loss"])
                tp1 = float(sig["tp1"])
                risk = abs(entry - sl) or 1.0
                sign = 1.0 if sig["direction"] == "BUY" else -1.0
                booked_r = round(0.4 * round(sign * (tp1 - entry) / risk, 2), 2)
                await update_signal_outcome(
                    sig["id"],
                    status="EXPIRED",
                    tp1_hit=True,
                    close_price=price,
                    result_r=booked_r,
                    outcome_note="Auto-expired after 48h (40% TP1 booked earlier).",
                    closed_at=utc_now_iso(),
                )
            else:
                await update_signal_outcome(
                    sig["id"],
                    status="EXPIRED",
                    close_price=price,
                    result_r=0.0,
                    outcome_note="Auto-expired after 48h without hitting TP2/SL.",
                    closed_at=utc_now_iso(),
                )
            updated_count += 1

    return updated_count


async def grader_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            await grade_open_signals_once()
        except Exception:
            # One failing cycle must not kill the background loop; next tick retries.
            pass
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=settings.auto_grader_interval_sec)
        except TimeoutError:
            continue
