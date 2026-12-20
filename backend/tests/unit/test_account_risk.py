"""Tests for app.services.account_risk and Daily DD Guard Telegram alerts."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.services import account_risk, telegram_service


def _reset_account_risk_state() -> None:
    account_risk._state.update(
        {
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
            "max_daily_dd_pct": 2.5,
            "remaining_dd_pct": 2.5,
            "guard_triggered": False,
            "updated_at": None,
            "_ts": 0.0,
            "_alerted_warn_day": None,
            "_alerted_lock_day": None,
            "_pending_alert": None,
        }
    )


@pytest.mark.unit
class TestDailyDDGuardAlerts:
    def setup_method(self) -> None:
        _reset_account_risk_state()

    def test_warning_and_locked_fire_once_per_day(self) -> None:
        # Start day at $10,000 equity (0% DD)
        status = account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=10000.0, max_daily_dd_pct=2.5
        )
        assert status["daily_drawdown_pct"] == 0.0
        assert account_risk.pop_pending_dd_alert() is None

        # Drop to 1.0% DD (below 1.5% warning) -> no alert
        account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=9900.0, max_daily_dd_pct=2.5
        )
        assert account_risk.pop_pending_dd_alert() is None

        # Drop to 1.5% DD -> WARNING once
        status = account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=9850.0, max_daily_dd_pct=2.5
        )
        assert status["daily_drawdown_pct"] == 1.5
        assert status["guard_triggered"] is False
        assert account_risk.pop_pending_dd_alert() == "WARNING"
        assert account_risk.pop_pending_dd_alert() is None

        # Further drop to 2.0% DD same day -> still no duplicate WARNING
        account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=9800.0, max_daily_dd_pct=2.5
        )
        assert account_risk.pop_pending_dd_alert() is None

        # Drop to 2.5% DD -> LOCKED once
        status = account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=9750.0, max_daily_dd_pct=2.5
        )
        assert status["guard_triggered"] is True
        assert status["status"] == "LOCKED_DAILY_DD"
        assert account_risk.pop_pending_dd_alert() == "LOCKED"

        # Subsequent snapshot at 3.0% DD same day -> no duplicate LOCKED
        account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=9700.0, max_daily_dd_pct=2.5
        )
        assert account_risk.pop_pending_dd_alert() is None

    def test_direct_jump_to_lock_suppresses_later_warning(self) -> None:
        account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=10000.0, max_daily_dd_pct=2.5
        )
        account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=9700.0, max_daily_dd_pct=2.5
        )
        assert account_risk.pop_pending_dd_alert() == "LOCKED"

        # Recovery to 1.8% DD same day should not re-fire WARNING
        account_risk.update_account_snapshot(
            broker="Exness", balance=10000.0, equity=9820.0, max_daily_dd_pct=2.5
        )
        assert account_risk.pop_pending_dd_alert() is None

    @pytest.mark.asyncio
    async def test_notify_daily_dd_guard_formats_messages(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_send = AsyncMock(return_value={"sent": True})
        monkeypatch.setattr(telegram_service, "send_telegram_message", mock_send)

        risk: dict[str, Any] = {
            "broker": "Exness",
            "trading_day": "2026-12-20",
            "daily_drawdown_pct": 2.55,
            "max_daily_dd_pct": 2.5,
            "remaining_dd_pct": 0.0,
            "equity": 9745.0,
            "daily_pnl": -255.0,
        }

        res_warn = await telegram_service.notify_daily_dd_guard(risk, "WARNING")
        assert res_warn == {"sent": True}
        warn_text = mock_send.call_args_list[0].args[0]
        assert "DAILY DD WARNING" in warn_text
        assert "2.55% / 2.50%" in warn_text

        res_lock = await telegram_service.notify_daily_dd_guard(risk, "LOCKED")
        assert res_lock == {"sent": True}
        lock_text = mock_send.call_args_list[1].args[0]
        assert "DAILY DD LOCK TRIGGERED" in lock_text
        assert "Exness" in lock_text
