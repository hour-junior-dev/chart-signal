"""Shared pytest fixtures for the AI Signal backend test suite."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.database import Base, Candle, Signal, get_session
from app.main import app


@pytest.fixture(scope="session")
def event_loop() -> Any:
    """Create a session-scoped event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def db_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Create a fresh in-memory SQLite database for each test."""
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(
    db_engine: AsyncEngine,
) -> AsyncGenerator[AsyncSession, None]:
    """Create a database session bound to the test engine."""
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_engine: AsyncEngine) -> AsyncGenerator[AsyncClient, None]:
    """Create an HTTP client bound to the app, using the test database."""

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_session] = override_get_session

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


def make_signal_kwargs(**overrides: Any) -> dict[str, Any]:
    """Build valid Signal kwargs with sensible defaults."""
    now = datetime.now(UTC)
    defaults: dict[str, Any] = {
        "ticket": f"T-{now.strftime('%Y%m%d%H%M%S%f')}",
        "symbol": "XAUUSD",
        "direction": "BUY",
        "entry_price": 2650.0,
        "stop_loss": 2645.0,
        "take_profit_1": 2660.0,
        "take_profit_2": 2670.0,
        "lot_size": 0.01,
        "status": "OPEN",
        "source": "SMC_ICT_v6",
        "confidence": 80,
        "timeframe": "M15",
    }
    defaults.update(overrides)
    return defaults


@pytest_asyncio.fixture
async def sample_signal(db_session: AsyncSession) -> Signal:
    """Insert a single sample signal into the test database."""
    signal = Signal(**make_signal_kwargs())
    db_session.add(signal)
    await db_session.commit()
    await db_session.refresh(signal)
    return signal


@pytest_asyncio.fixture
async def graded_signals(db_session: AsyncSession) -> list[Signal]:
    """Insert a mix of graded signals for track-record computations."""
    now = datetime.now(UTC)
    fixtures: list[dict[str, Any]] = [
        {"ticket": "G-001", "grade": "TP1", "grade_r": 1.5, "status": "TP1_HIT"},
        {"ticket": "G-002", "grade": "TP2", "grade_r": 3.0, "status": "TP2_HIT"},
        {"ticket": "G-003", "grade": "SL", "grade_r": -1.0, "status": "SL_HIT"},
        {"ticket": "G-004", "grade": "BE", "grade_r": 0.0, "status": "CLOSED"},
        {"ticket": "G-005", "grade": "TP1", "grade_r": 1.2, "status": "TP1_HIT", "symbol": "EURUSD"},
        {"ticket": "SIM-001", "grade": "TP1", "grade_r": 2.0, "status": "TP1_HIT"},
    ]
    signals: list[Signal] = []
    for i, fixture in enumerate(fixtures):
        kwargs = make_signal_kwargs(
            **fixture,
            created_at=now - timedelta(hours=len(fixtures) - i),
        )
        signal = Signal(**kwargs)
        signals.append(signal)
        db_session.add(signal)
    await db_session.commit()
    return signals


@pytest_asyncio.fixture
async def sample_candles(db_session: AsyncSession) -> list[Candle]:
    """Insert a short series of candles for a symbol/timeframe."""
    base_time = datetime(2026, 12, 15, 0, 0, tzinfo=UTC)
    candles: list[Candle] = []
    price = 2650.0
    for i in range(10):
        open_price = price
        close_price = price + (1.0 if i % 2 == 0 else -0.5)
        candle = Candle(
            symbol="XAUUSD",
            timeframe="M15",
            timestamp=base_time + timedelta(minutes=15 * i),
            open_price=open_price,
            high_price=max(open_price, close_price) + 0.5,
            low_price=min(open_price, close_price) - 0.5,
            close_price=close_price,
            volume=100 + i,
            source="test",
        )
        candles.append(candle)
        db_session.add(candle)
        price = close_price
    await db_session.commit()
    return candles
