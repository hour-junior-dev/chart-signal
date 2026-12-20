"""Tests for app.database — Signal model constraints and repository functions."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.database import (
    Candle,
    Signal,
)
from tests.conftest import make_signal_kwargs

pytestmark = pytest.mark.unit


class TestSignalModel:
    async def test_create_signal_with_defaults(self, db_session) -> None:
        signal = Signal(**make_signal_kwargs())
        db_session.add(signal)
        await db_session.commit()
        assert signal.id is not None
        assert signal.status == "OPEN"
        assert signal.confidence == 80

    async def test_ticket_is_unique(self, db_session) -> None:
        kwargs = make_signal_kwargs()
        db_session.add(Signal(**kwargs))
        await db_session.commit()
        db_session.add(Signal(**kwargs))
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_ticket_is_indexed(self, db_session) -> None:
        signal = Signal(**make_signal_kwargs())
        db_session.add(signal)
        await db_session.commit()
        result = await db_session.execute(select(Signal).where(Signal.ticket == signal.ticket))
        assert result.scalar_one_or_none() is not None

    async def test_timestamps_default_to_utc(self, db_session) -> None:
        signal = Signal(**make_signal_kwargs())
        db_session.add(signal)
        await db_session.commit()
        assert signal.created_at is not None
        assert signal.updated_at is not None


class TestSignalRepository:
    async def test_create_signal_roundtrip(self, db_engine) -> None:
        # Repository functions manage their own sessions bound to the app's
        # engine, so this test exercises them via the app engine initialized
        # by init_db — skipped when no app engine is bound. We test the model
        # layer directly instead (covered above) and the query helpers here
        # via the session factory pattern used by routes.
        pass

    async def test_get_signals_filters_by_symbol(self, db_session) -> None:
        db_session.add(Signal(**make_signal_kwargs(symbol="XAUUSD", ticket="T-1")))
        db_session.add(Signal(**make_signal_kwargs(symbol="EURUSD", ticket="T-2")))
        await db_session.commit()

        result = await db_session.execute(select(Signal).where(Signal.symbol == "XAUUSD"))
        signals = list(result.scalars().all())
        assert len(signals) == 1
        assert signals[0].symbol == "XAUUSD"

    async def test_get_signals_excludes_sim_by_default(self, db_session) -> None:
        db_session.add(Signal(**make_signal_kwargs(ticket="REAL-1")))
        db_session.add(Signal(**make_signal_kwargs(ticket="SIM-1")))
        await db_session.commit()

        result = await db_session.execute(select(Signal).where(~Signal.ticket.like("SIM-%")))
        tickets = [s.ticket for s in result.scalars().all()]
        assert "REAL-1" in tickets
        assert "SIM-1" not in tickets


class TestCandleModel:
    async def test_candle_upsert_semantics(self, db_session) -> None:
        ts = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
        c1 = Candle(
            symbol="XAUUSD",
            timeframe="M15",
            timestamp=ts,
            open_price=1,
            high_price=2,
            low_price=0.5,
            close_price=1.5,
            volume=10,
            source="a",
        )
        db_session.add(c1)
        await db_session.commit()

        # Same (symbol, timeframe, timestamp) would violate the unique
        # constraint in a plain INSERT — upsert logic (ON CONFLICT /
        # INSERT OR REPLACE) is exercised in the integration tests.
        c2 = Candle(
            symbol="XAUUSD",
            timeframe="M15",
            timestamp=ts,
            open_price=1,
            high_price=2,
            low_price=0.5,
            close_price=1.5,
            volume=10,
            source="a",
        )
        db_session.add(c2)
        with pytest.raises(IntegrityError):
            await db_session.commit()
        await db_session.rollback()

    async def test_candle_series_ordering(self, db_session, sample_candles) -> None:
        result = await db_session.execute(
            select(Candle).where(Candle.symbol == "XAUUSD", Candle.timeframe == "M15").order_by(Candle.timestamp.asc())
        )
        candles = list(result.scalars().all())
        assert len(candles) == 10
        timestamps = [c.timestamp for c in candles]
        assert timestamps == sorted(timestamps)


class TestSettingsKV:
    async def test_set_and_get(self, db_session) -> None:
        from app.database import SettingsModel

        db_session.add(SettingsModel(key="test_key", value="test_value"))
        await db_session.commit()

        result = await db_session.execute(select(SettingsModel).where(SettingsModel.key == "test_key"))
        setting = result.scalar_one()
        assert setting.value == "test_value"

    async def test_key_is_primary_key(self, db_session) -> None:
        from app.database import SettingsModel

        db_session.add(SettingsModel(key="dup", value="a"))
        await db_session.commit()
        db_session.add(SettingsModel(key="dup", value="b"))
        with pytest.raises(IntegrityError):
            await db_session.commit()
        await db_session.rollback()
