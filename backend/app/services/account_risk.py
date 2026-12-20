"""Live MT5 account equity & daily drawdown guard (default 2.5% daily DD limit)."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta
from typing import Any

KH_TZ_OFFSET = timedelta(hours=7)
DEFAULT_DAILY_DD_LIMIT_PCT = float(os.getenv("DAILY_DD_LIMIT_PCT", "2.5"))
ACCOUNT_STALE_SEC = 120.0

_state: dict[str, Any] = {
    "connected": False,
    "broker": None,
    "trading_day": None,
    "day_start_equity": None,
    "day_peak_equity": None,
    "balance": None,
    "equity": None,
    "floating_pnl": None,
    "margin_level": None,
    "daily_pnl": 0.0,
    "daily_drawdown_pct": 0.0,
    "max_daily_dd_pct": DEFAULT_DAILY_DD_LIMIT_PCT,
    "remaining_dd_pct": DEFAULT_DAILY_DD_LIMIT_PCT,
    "guard_triggered": False,
    "updated_at": None,
    "_ts": 0.0,
    "_alerted_warn_day": None,
    "_alerted_lock_day": None,
    "_pending_alert": None,
}


def _current_kh_day() -> str:
    return (datetime.now(UTC) + KH_TZ_OFFSET).strftime("%Y-%m-%d")


def update_account_snapshot(
    *,
    broker: str,
    balance: float | None = None,
    equity: float | None = None,
    floating_pnl: float | None = None,
    daily_pnl: float | None = None,
    margin_level: float | None = None,
    max_daily_dd_pct: float | None = None,
) -> dict[str, Any]:
    """Update live MT5 account state and recompute the 2.5% daily drawdown guard."""
    today = _current_kh_day()
    limit_pct = float(max_daily_dd_pct if max_daily_dd_pct is not None else _state["max_daily_dd_pct"])

    # Prefer equity; fall back to balance if equity omitted
    live_equity = equity if equity is not None else balance
    if live_equity is None or live_equity <= 0:
        return get_account_risk_status()

    # Reset daily baseline on new Cambodia trading day or first snapshot
    if _state["trading_day"] != today or not _state["day_start_equity"]:
        baseline = (live_equity - daily_pnl) if daily_pnl is not None else (balance or live_equity)
        _state["trading_day"] = today
        _state["day_start_equity"] = round(baseline, 2)
        _state["day_peak_equity"] = round(max(baseline, live_equity), 2)
    else:
        _state["day_peak_equity"] = round(max(float(_state["day_peak_equity"] or live_equity), live_equity), 2)

    start_eq = float(_state["day_start_equity"])
    computed_daily_pnl = float(daily_pnl) if daily_pnl is not None else (live_equity - start_eq)
    dd_pct = max(0.0, ((start_eq - live_equity) / start_eq) * 100.0) if start_eq > 0 else 0.0

    _state["connected"] = True
    _state["broker"] = broker or _state["broker"] or "MT5"
    _state["balance"] = round(float(balance), 2) if balance is not None else _state["balance"]
    _state["equity"] = round(float(live_equity), 2)
    _state["floating_pnl"] = round(float(floating_pnl), 2) if floating_pnl is not None else _state["floating_pnl"]
    _state["margin_level"] = round(float(margin_level), 2) if margin_level is not None else _state["margin_level"]
    _state["daily_pnl"] = round(computed_daily_pnl, 2)
    _state["daily_drawdown_pct"] = round(dd_pct, 2)
    _state["max_daily_dd_pct"] = round(limit_pct, 2)
    _state["remaining_dd_pct"] = round(max(0.0, limit_pct - dd_pct), 2)
    _state["guard_triggered"] = dd_pct >= limit_pct
    _state["updated_at"] = datetime.now(UTC).isoformat()
    _state["_ts"] = time.time()

    # Queue at most one WARNING (60% of limit, e.g. 1.5%) and one LOCKED (100%, e.g. 2.5%) alert per trading day
    warn_pct = round(limit_pct * 0.6, 2)
    if dd_pct >= limit_pct and _state["_alerted_lock_day"] != today:
        _state["_alerted_lock_day"] = today
        _state["_alerted_warn_day"] = today
        _state["_pending_alert"] = "LOCKED"
    elif dd_pct >= warn_pct and _state["_alerted_warn_day"] != today:
        _state["_alerted_warn_day"] = today
        _state["_pending_alert"] = "WARNING"

    return get_account_risk_status()


def pop_pending_dd_alert() -> str | None:
    """Return and clear any newly triggered daily DD alert level ('WARNING' or 'LOCKED')."""
    level = _state.get("_pending_alert")
    _state["_pending_alert"] = None
    return str(level) if level else None


def get_account_risk_status() -> dict[str, Any]:
    """Return current MT5 equity & 2.5% daily drawdown guard snapshot."""
    stale = not _state["_ts"] or (time.time() - float(_state["_ts"])) > ACCOUNT_STALE_SEC
    return {
        "connected": bool(_state["connected"] and not stale),
        "stale": stale,
        "broker": _state["broker"],
        "trading_day": _state["trading_day"],
        "day_start_equity": _state["day_start_equity"],
        "day_peak_equity": _state["day_peak_equity"],
        "balance": _state["balance"],
        "equity": _state["equity"],
        "floating_pnl": _state["floating_pnl"],
        "margin_level": _state["margin_level"],
        "daily_pnl": _state["daily_pnl"],
        "daily_drawdown_pct": _state["daily_drawdown_pct"],
        "max_daily_dd_pct": _state["max_daily_dd_pct"],
        "remaining_dd_pct": _state["remaining_dd_pct"],
        "guard_triggered": bool(_state["guard_triggered"]),
        "status": "LOCKED_DAILY_DD" if _state["guard_triggered"] else ("LIVE" if not stale else "WAITING_MT5"),
        "updated_at": _state["updated_at"],
    }
