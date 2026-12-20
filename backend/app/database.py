from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.sqlite import JSON as SQLiteJSON
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.elements import TextClause

from app.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def get_json_type() -> type[JSON]:
    """Return appropriate JSON type based on database dialect."""
    if settings.database_url.startswith("postgresql"):
        return JSONB
    return SQLiteJSON


class Signal(Base):
    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)  # BUY, SELL, WAIT
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit_1: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit_2: Mapped[float | None] = mapped_column(Float, nullable=True)
    lot_size: Mapped[float] = mapped_column(Float, default=0.01)
    status: Mapped[str] = mapped_column(
        String(20), default="OPEN", index=True
    )  # OPEN, TP1_HIT, TP2_HIT, SL_HIT, CLOSED, CANCELLED
    source: Mapped[str] = mapped_column(
        String(30), index=True, nullable=False
    )  # SMC_ICT_v8, Active_Scalper_v8 (legacy: SMC_ICT_v6, Active_Scalper_v6, M1_Fast_v3), AI_GEMINI, MANUAL
    confidence: Mapped[int] = mapped_column(Integer, default=0)  # 0-100
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    ai_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_data: Mapped[dict[str, Any] | None] = mapped_column(get_json_type(), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC)
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    # Grading fields
    grade: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)  # TP1, TP2, SL, BE, OPEN
    grade_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_favorable_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_adverse_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_signals_symbol_status_created", "symbol", "status", "created_at"),
        Index("ix_signals_source_created", "source", "created_at"),
    )


class Candle(Base):
    __tablename__ = "candles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    timeframe: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    open_price: Mapped[float] = mapped_column(Float, nullable=False)
    high_price: Mapped[float] = mapped_column(Float, nullable=False)
    low_price: Mapped[float] = mapped_column(Float, nullable=False)
    close_price: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float] = mapped_column(Float, default=0)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="unknown")

    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "timestamp", name="uq_candle_symbol_tf_ts"),
        Index("ix_candles_symbol_tf_ts", "symbol", "timeframe", "timestamp"),
    )


class TrackRecordSnapshot(Base):
    __tablename__ = "track_record_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    period: Mapped[str] = mapped_column(String(20), index=True, nullable=False)  # daily, weekly, monthly, all
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    total_trades: Mapped[int] = mapped_column(Integer, default=0)
    wins: Mapped[int] = mapped_column(Integer, default=0)
    losses: Mapped[int] = mapped_column(Integer, default=0)
    win_rate: Mapped[float] = mapped_column(Float, default=0.0)
    profit_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_r: Mapped[float] = mapped_column(Float, default=0.0)
    avg_r: Mapped[float] = mapped_column(Float, default=0.0)
    max_drawdown_r: Mapped[float] = mapped_column(Float, default=0.0)
    expectancy: Mapped[float] = mapped_column(Float, default=0.0)

    breakdown_by_symbol: Mapped[dict[str, Any] | None] = mapped_column(get_json_type(), nullable=True)
    breakdown_by_source: Mapped[dict[str, Any] | None] = mapped_column(get_json_type(), nullable=True)
    breakdown_by_hour: Mapped[dict[str, Any] | None] = mapped_column(get_json_type(), nullable=True)
    breakdown_by_grade: Mapped[dict[str, Any] | None] = mapped_column(get_json_type(), nullable=True)

    equity_curve: Mapped[list[float] | None] = mapped_column(get_json_type(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))

    __table_args__ = (UniqueConstraint("period", "period_start", name="uq_track_record_period"),)


class SettingsModel(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC)
    )


# Engine and Session Factory
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_engine_lock = asyncio.Lock()


def get_engine() -> AsyncEngine:
    if _engine is None:
        raise RuntimeError("Database engine not initialized. Call init_db() first.")
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        raise RuntimeError("Database session factory not initialized. Call init_db() first.")
    return _session_factory


async def init_db() -> None:
    """Initialize database engine and create tables."""
    global _engine, _session_factory

    async with _engine_lock:
        if _engine is not None:
            return

        db_url = settings.database_url
        logger.info(f"Initializing database: {db_url}")

        connect_args = {}
        if db_url.startswith("sqlite"):
            connect_args = {"check_same_thread": False}
            # Use NullPool for SQLite to avoid connection issues
            _engine = create_async_engine(
                db_url,
                echo=settings.database_echo,
                connect_args=connect_args,
                poolclass=NullPool,
            )
        else:
            # PostgreSQL with connection pooling
            _engine = create_async_engine(
                db_url,
                echo=settings.database_echo,
                pool_size=settings.database_pool_size,
                max_overflow=settings.database_max_overflow,
                pool_pre_ping=True,
            )

        _session_factory = async_sessionmaker(
            _engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

        # Create tables
        async with _engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        # Enable WAL mode for SQLite
        if db_url.startswith("sqlite"):
            async with _engine.begin() as conn:
                await conn.execute(text("PRAGMA journal_mode=WAL;"))
                await conn.execute(text("PRAGMA synchronous=NORMAL;"))
                await conn.execute(text("PRAGMA cache_size=-32768;"))  # 32MB cache
                await conn.execute(text("PRAGMA temp_store=MEMORY;"))

        logger.info("Database initialized successfully")


async def close_db() -> None:
    """Close database connections."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("Database connections closed")


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding a database session.

    Commits on success, rolls back on error. NOT decorated with
    @asynccontextmanager — FastAPI consumes the generator directly, and
    double-wrapping a context manager makes every DB-backed route 500.
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


@asynccontextmanager
async def session_scope() -> AsyncGenerator[AsyncSession, None]:
    """Context-manager form of get_session for non-route callers.

    Usage: ``async with session_scope() as session: ...``
    """
    async for session in get_session():
        yield session


# ============================================================================
# Repository Functions
# ============================================================================


async def create_signal(
    ticket: str,
    symbol: str,
    direction: str,
    entry_price: float,
    stop_loss: float,
    take_profit_1: float,
    take_profit_2: float | None,
    lot_size: float,
    source: str,
    confidence: int,
    timeframe: str,
    ai_reasoning: str | None = None,
    meta_data: dict[str, Any] | None = None,
) -> Signal:
    async with session_scope() as session:
        signal = Signal(
            ticket=ticket,
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit_1=take_profit_1,
            take_profit_2=take_profit_2,
            lot_size=lot_size,
            source=source,
            confidence=confidence,
            timeframe=timeframe,
            ai_reasoning=ai_reasoning,
            meta_data=meta_data,
        )
        session.add(signal)
        await session.flush()
        await session.refresh(signal)
        return signal


async def get_signal(ticket: str) -> Signal | None:
    async with session_scope() as session:
        result = await session.execute(select(Signal).where(Signal.ticket == ticket))
        return result.scalar_one_or_none()


async def get_signals(
    symbol: str | None = None,
    status: str | None = None,
    source: str | None = None,
    limit: int = 100,
    offset: int = 0,
    include_sim: bool = False,
) -> list[Signal]:
    async with session_scope() as session:
        query = select(Signal).order_by(Signal.created_at.desc())

        if symbol:
            query = query.where(Signal.symbol == symbol)
        if status:
            query = query.where(Signal.status == status)
        if source:
            query = query.where(Signal.source == source)
        if not include_sim:
            query = query.where(~Signal.ticket.like("SIM-%"))

        query = query.limit(limit).offset(offset)
        result = await session.execute(query)
        return list(result.scalars().all())


async def update_signal_status(
    ticket: str,
    status: str | None = None,
    grade: str | None = None,
    grade_r: float | None = None,
    max_favorable_r: float | None = None,
    max_adverse_r: float | None = None,
) -> Signal | None:
    async with session_scope() as session:
        result = await session.execute(select(Signal).where(Signal.ticket == ticket))
        signal = result.scalar_one_or_none()
        if signal is None:
            return None

        if status is not None:
            signal.status = status
            if status in ("TP1_HIT", "TP2_HIT", "SL_HIT", "CLOSED", "CANCELLED"):
                signal.closed_at = datetime.now(UTC)
        if grade is not None:
            signal.grade = grade
        if grade_r is not None:
            signal.grade_r = grade_r
        if max_favorable_r is not None:
            signal.max_favorable_r = max_favorable_r
        if max_adverse_r is not None:
            signal.max_adverse_r = max_adverse_r

        await session.flush()
        await session.refresh(signal)
        return signal


def _candle_upsert_stmt() -> TextClause:
    """Dialect-specific candle upsert (INSERT OR REPLACE for SQLite, ON CONFLICT for PostgreSQL)."""
    if settings.database_url.startswith("postgresql"):
        return text(
            """
            INSERT INTO candles (symbol, timeframe, timestamp, open_price, high_price,
                                 low_price, close_price, volume, source)
            VALUES (:symbol, :timeframe, :timestamp, :open_price, :high_price,
                    :low_price, :close_price, :volume, :source)
            ON CONFLICT (symbol, timeframe, timestamp) DO UPDATE SET
                open_price = EXCLUDED.open_price,
                high_price = EXCLUDED.high_price,
                low_price = EXCLUDED.low_price,
                close_price = EXCLUDED.close_price,
                volume = EXCLUDED.volume,
                source = EXCLUDED.source
            """
        )
    return text(
        """
        INSERT OR REPLACE INTO candles (symbol, timeframe, timestamp, open_price,
                                        high_price, low_price, close_price, volume, source)
        VALUES (:symbol, :timeframe, :timestamp, :open_price, :high_price,
                :low_price, :close_price, :volume, :source)
        """
    )


async def upsert_candle(
    symbol: str,
    timeframe: str,
    timestamp: datetime,
    open_price: float,
    high_price: float,
    low_price: float,
    close_price: float,
    volume: float = 0,
    source: str = "unknown",
) -> Candle:
    async with session_scope() as session:
        await session.execute(
            _candle_upsert_stmt(),
            {
                "symbol": symbol,
                "timeframe": timeframe,
                "timestamp": timestamp,
                "open_price": open_price,
                "high_price": high_price,
                "low_price": low_price,
                "close_price": close_price,
                "volume": volume,
                "source": source,
            },
        )
        await session.flush()

        result = await session.execute(
            select(Candle).where(
                Candle.symbol == symbol,
                Candle.timeframe == timeframe,
                Candle.timestamp == timestamp,
            )
        )
        return result.scalar_one()


async def get_candles(
    symbol: str,
    timeframe: str,
    limit: int = 500,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
) -> list[Candle]:
    async with session_scope() as session:
        query = (
            select(Candle)
            .where(
                Candle.symbol == symbol,
                Candle.timeframe == timeframe,
            )
            .order_by(Candle.timestamp.desc())
            .limit(limit)
        )

        if start_time:
            query = query.where(Candle.timestamp >= start_time)
        if end_time:
            query = query.where(Candle.timestamp <= end_time)

        result = await session.execute(query)
        return list(result.scalars().all())


async def get_latest_candle(symbol: str, timeframe: str) -> Candle | None:
    async with session_scope() as session:
        result = await session.execute(
            select(Candle)
            .where(Candle.symbol == symbol, Candle.timeframe == timeframe)
            .order_by(Candle.timestamp.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()


async def compute_track_record(
    period: str = "all",
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    include_sim: bool = False,
) -> dict[str, Any]:
    """Compute track record metrics from graded signals."""
    async with session_scope() as session:
        query = select(Signal).where(
            Signal.grade.isnot(None),
            ~Signal.status.in_(("OPEN", "TP1_HIT", "WAIT")),
        )

        if not include_sim:
            query = query.where(~Signal.ticket.like("SIM-%"))

        if start_date:
            query = query.where(Signal.created_at >= start_date)
        if end_date:
            query = query.where(Signal.created_at <= end_date)

        result = await session.execute(query)
        signals = list(result.scalars().all())

        if not signals:
            return {
                "total_trades": 0,
                "wins": 0,
                "losses": 0,
                "breakeven": 0,
                "win_rate": 0.0,
                "profit_factor": None,
                "total_r": 0.0,
                "avg_r": 0.0,
                "max_drawdown_r": 0.0,
                "expectancy": 0.0,
                "breakdown_by_symbol": {},
                "breakdown_by_source": {},
                "breakdown_by_hour": {},
                "breakdown_by_grade": {},
                "equity_curve": [],
            }

        # Filter by grade — keep (signal, r) pairs so the r value is a definite float
        graded_pairs: list[tuple[Signal, float]] = [(s, s.grade_r) for s in signals if s.grade_r is not None]

        wins = [s for s, r in graded_pairs if r > 0]
        losses = [s for s, r in graded_pairs if r < 0]
        breakeven = [s for s, r in graded_pairs if r == 0]

        total_r = sum(r for _, r in graded_pairs)
        gross_profit = sum(r for s, r in graded_pairs if r > 0)
        gross_loss = abs(sum(r for s, r in graded_pairs if r < 0))

        # Equity curve
        equity = 0.0
        equity_curve = []
        max_equity = 0.0
        max_drawdown = 0.0

        for _s, r in sorted(graded_pairs, key=lambda p: p[0].graded_at or p[0].created_at):
            equity += r
            equity_curve.append(equity)
            max_equity = max(max_equity, equity)
            drawdown = max_equity - equity
            max_drawdown = max(max_drawdown, drawdown)

        # Breakdowns
        def breakdown_by(field: str) -> dict[str, Any]:
            groups: dict[str, list[tuple[Signal, float]]] = {}
            for s, r in graded_pairs:
                key = str(getattr(s, field))
                if key not in groups:
                    groups[key] = []
                groups[key].append((s, r))

            result: dict[str, Any] = {}
            for key, group in groups.items():
                g_wins = [r for _, r in group if r > 0]
                g_losses = [r for _, r in group if r < 0]
                g_total_r = sum(r for _, r in group)
                result[key] = {
                    "trades": len(group),
                    "wins": len(g_wins),
                    "losses": len(g_losses),
                    "win_rate": round(len(g_wins) / len(group) * 100, 2) if group else 0,
                    "total_r": round(g_total_r, 2),
                    "avg_r": round(g_total_r / len(group), 2) if group else 0,
                }
            return result

        # Hour breakdown (using Cambodia timezone)
        import pytz

        kh_tz = pytz.timezone("Asia/Phnom_Penh")

        hour_groups: dict[int, list[tuple[Signal, float]]] = {}
        for s, r in graded_pairs:
            dt = s.graded_at or s.created_at
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            kh_hour = dt.astimezone(kh_tz).hour
            if kh_hour not in hour_groups:
                hour_groups[kh_hour] = []
            hour_groups[kh_hour].append((s, r))

        breakdown_by_hour: dict[str, Any] = {}
        for hour in sorted(hour_groups.keys()):
            group = hour_groups[hour]
            g_wins = [r for _, r in group if r > 0]
            g_losses = [r for _, r in group if r < 0]
            g_total_r = sum(r for _, r in group)
            breakdown_by_hour[str(hour)] = {
                "trades": len(group),
                "wins": len(g_wins),
                "losses": len(g_losses),
                "win_rate": round(len(g_wins) / len(group) * 100, 2) if group else 0,
                "total_r": round(g_total_r, 2),
                "avg_r": round(g_total_r / len(group), 2) if group else 0,
            }

        return {
            "total_trades": len(graded_pairs),
            "wins": len(wins),
            "losses": len(losses),
            "breakeven": len(breakeven),
            "win_rate": round(len(wins) / len(graded_pairs) * 100, 2) if graded_pairs else 0,
            "profit_factor": round(gross_profit / gross_loss, 2) if gross_loss > 0 else None,
            "total_r": round(total_r, 2),
            "avg_r": round(total_r / len(graded_pairs), 2) if graded_pairs else 0,
            "max_drawdown_r": round(max_drawdown, 2),
            "expectancy": round(total_r / len(graded_pairs), 2) if graded_pairs else 0,
            "breakdown_by_symbol": breakdown_by("symbol"),
            "breakdown_by_source": breakdown_by("source"),
            "breakdown_by_hour": breakdown_by_hour,
            "breakdown_by_grade": breakdown_by("grade"),
            "equity_curve": [round(x, 2) for x in equity_curve],
        }


async def save_track_record_snapshot(
    data: dict[str, Any], period: str, period_start: datetime, period_end: datetime
) -> TrackRecordSnapshot:
    async with session_scope() as session:
        snapshot = TrackRecordSnapshot(
            period=period,
            period_start=period_start,
            period_end=period_end,
            total_trades=data.get("total_trades", 0),
            wins=data.get("wins", 0),
            losses=data.get("losses", 0),
            win_rate=data.get("win_rate", 0.0),
            profit_factor=data.get("profit_factor"),
            total_r=data.get("total_r", 0.0),
            avg_r=data.get("avg_r", 0.0),
            max_drawdown_r=data.get("max_drawdown_r", 0.0),
            expectancy=data.get("expectancy", 0.0),
            breakdown_by_symbol=data.get("breakdown_by_symbol"),
            breakdown_by_source=data.get("breakdown_by_source"),
            breakdown_by_hour=data.get("breakdown_by_hour"),
            breakdown_by_grade=data.get("breakdown_by_grade"),
            equity_curve=data.get("equity_curve"),
        )
        session.add(snapshot)
        await session.flush()
        await session.refresh(snapshot)
        return snapshot


async def get_setting(key: str, default: str | None = None) -> str | None:
    async with session_scope() as session:
        result = await session.execute(select(SettingsModel).where(SettingsModel.key == key))
        setting = result.scalar_one_or_none()
        return setting.value if setting else default


async def set_setting(key: str, value: str, description: str | None = None) -> SettingsModel:
    async with session_scope() as session:
        result = await session.execute(select(SettingsModel).where(SettingsModel.key == key))
        setting = result.scalar_one_or_none()
        if setting:
            setting.value = value
            if description:
                setting.description = description
        else:
            setting = SettingsModel(key=key, value=value, description=description)
            session.add(setting)
        await session.flush()
        await session.refresh(setting)
        return setting


async def get_all_settings() -> dict[str, str]:
    async with session_scope() as session:
        result = await session.execute(select(SettingsModel))
        settings_list = result.scalars().all()
        return {s.key: s.value for s in settings_list}


# ============================================================================
# Legacy dict-based adapters (used by grader / auto_scanner / market_data)
# ============================================================================


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _signal_to_legacy_dict(sig: Signal) -> dict[str, Any]:
    """Shape a Signal row as the dict the legacy consumers expect."""
    return {
        "id": sig.id,
        "ticket": sig.ticket,
        "ea_ticket": sig.ticket,
        "symbol": sig.symbol,
        "direction": sig.direction,
        "entry_price": sig.entry_price,
        "stop_loss": sig.stop_loss,
        "tp1": sig.take_profit_1,
        "tp2": sig.take_profit_2,
        "lot_size": sig.lot_size,
        "status": sig.status,
        "source": sig.source,
        "confidence": sig.confidence,
        "timeframe": sig.timeframe,
        "opened_at": sig.created_at.isoformat() if sig.created_at else utc_now_iso(),
        "tp1_hit": sig.status in ("TP1_HIT", "TP2_HIT"),
        "closed_at": sig.closed_at.isoformat() if sig.closed_at else None,
        "result_r": sig.grade_r,
        "outcome_note": sig.ai_reasoning,
    }


async def get_open_signals(include_sim: bool = False) -> list[dict[str, Any]]:
    """All signals still running (OPEN or TP1_HIT), newest first, as legacy dicts."""
    async with session_scope() as session:
        query = select(Signal).where(Signal.status.in_(["OPEN", "TP1_HIT"]))
        if not include_sim:
            query = query.where(~Signal.ticket.like("SIM-%"))
        query = query.order_by(Signal.created_at.desc())
        result = await session.execute(query)
        return [_signal_to_legacy_dict(s) for s in result.scalars().all()]


async def list_signals(
    symbol: str | None = None,
    limit: int = 100,
    include_sim: bool = False,
) -> list[dict[str, Any]]:
    """Most recent signals as legacy dicts (optionally filtered by symbol)."""
    async with session_scope() as session:
        query = select(Signal)
        if symbol:
            query = query.where(Signal.symbol == symbol)
        if not include_sim:
            query = query.where(~Signal.ticket.like("SIM-%"))
        query = query.order_by(Signal.created_at.desc()).limit(limit)
        result = await session.execute(query)
        return [_signal_to_legacy_dict(s) for s in result.scalars().all()]


_LEGACY_META_KEYS = frozenset(
    {
        "engine_mode",
        "data_source",
        "regime",
        "session_kh",
        "rr_tp1",
        "rr_tp2",
        "reasons",
        "warnings",
        "indicators",
        # Khmer summary lives in meta so _signal_to_legacy_dict keeps serving it.
        "summary_kh",
    }
)


async def insert_signal(payload: dict[str, Any]) -> dict[str, Any]:
    """Insert a scanner-produced signal (tp1/tp2 keys, no ticket) and return the legacy dict."""
    meta = {k: v for k, v in payload.items() if k in _LEGACY_META_KEYS}
    ticket = payload.get("ticket") or (
        f"SCAN-{payload.get('source', 'AUTO')}-{payload.get('symbol', 'NA')}-"
        f"{int(datetime.now(UTC).timestamp())}-{uuid.uuid4().hex[:6]}"
    )
    async with session_scope() as session:
        signal = Signal(
            ticket=str(ticket),
            symbol=payload["symbol"],
            direction=payload["direction"],
            entry_price=float(payload["entry_price"]),
            stop_loss=float(payload["stop_loss"]),
            take_profit_1=float(payload["tp1"]),
            take_profit_2=float(payload["tp2"]) if payload.get("tp2") is not None else None,
            lot_size=float(payload.get("lot_size", 0.01)),
            source=payload["source"],
            confidence=int(payload.get("confidence", 0)),
            timeframe=payload.get("timeframe", "5m"),
            ai_reasoning=payload.get("summary_en"),
            meta_data=meta,
            status=payload.get("status", "OPEN"),
        )
        session.add(signal)
        await session.flush()
        await session.refresh(signal)
        return _signal_to_legacy_dict(signal)


async def update_signal_outcome(
    signal_id: int,
    *,
    status: str,
    tp1_hit: bool | None = None,
    close_price: float | None = None,
    result_r: float | None = None,
    max_favorable_r: float | None = None,
    max_adverse_r: float | None = None,
    outcome_note: str | None = None,
    closed_at: str | None = None,
) -> dict[str, Any] | None:
    """Update grading fields keyed by row id; returns the updated legacy dict for Telegram."""
    async with session_scope() as session:
        result = await session.execute(select(Signal).where(Signal.id == signal_id))
        signal = result.scalar_one_or_none()
        if signal is None:
            return None

        signal.status = status
        meta = dict(signal.meta_data or {})
        if tp1_hit is not None:
            meta["tp1_hit"] = tp1_hit
        if close_price is not None:
            # Legacy close_price may arrive as None only when still running; keep last known value otherwise
            meta["close_price"] = close_price
        if max_favorable_r is not None:
            prev_mfe = float(meta.get("max_favorable_r") or 0.0)
            meta["max_favorable_r"] = round(max(prev_mfe, float(max_favorable_r)), 2)
        if max_adverse_r is not None:
            prev_mae = float(meta.get("max_adverse_r") or 0.0)
            meta["max_adverse_r"] = round(max(prev_mae, float(max_adverse_r)), 2)
        signal.meta_data = meta
        if result_r is not None:
            signal.grade_r = result_r
        if outcome_note is not None:
            signal.ai_reasoning = outcome_note
        if status in ("TP2_HIT", "SL_HIT", "CLOSED", "CANCELLED", "EXPIRED", "BREAKEVEN"):
            signal.closed_at = datetime.fromisoformat(closed_at) if closed_at else datetime.now(UTC)
        signal.grade = {
            "TP2_HIT": "TP2",
            "SL_HIT": "SL",
            "BREAKEVEN": "BE",
        }.get(status, signal.grade)

        await session.flush()
        await session.refresh(signal)
        legacy = _signal_to_legacy_dict(signal)
        if close_price is not None:
            legacy["close_price"] = close_price
        if "max_favorable_r" in meta:
            legacy["max_favorable_r"] = meta["max_favorable_r"]
        if "max_adverse_r" in meta:
            legacy["max_adverse_r"] = meta["max_adverse_r"]
        return legacy


async def archive_candles(
    symbol: str,
    timeframe: str,
    candles: list[dict[str, Any]],
) -> int:
    """Bulk-upsert candle dicts ({time in ms, open, high, low, close, volume}); returns rows written."""
    if not candles:
        return 0
    stored = 0
    async with session_scope() as session:
        for c in candles:
            ts_ms = float(c["time"])
            ts = datetime.fromtimestamp(ts_ms / 1000.0 if ts_ms > 10_000_000_000 else ts_ms, tz=UTC)
            await session.execute(
                _candle_upsert_stmt(),
                {
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "timestamp": ts,
                    "open_price": float(c["open"]),
                    "high_price": float(c["high"]),
                    "low_price": float(c["low"]),
                    "close_price": float(c["close"]),
                    "volume": float(c.get("volume", 0.0)),
                    "source": "mt5_bridge",
                },
            )
            stored += 1
        await session.flush()
    return stored


async def get_archived_candles(
    symbol: str,
    timeframe: str,
    since_ts: float = 0.0,
) -> list[dict[str, Any]]:
    """Archived candle dicts ({time in ms, open, high, low, close, volume}) at/after since_ts (epoch s)."""
    since_dt = datetime.fromtimestamp(since_ts, tz=UTC) if since_ts > 0 else None
    async with session_scope() as session:
        query = (
            select(Candle)
            .where(Candle.symbol == symbol, Candle.timeframe == timeframe)
            .order_by(Candle.timestamp.asc())
        )
        if since_dt is not None:
            query = query.where(Candle.timestamp >= since_dt)
        result = await session.execute(query)
        return [
            {
                "time": int(c.timestamp.timestamp() * 1000),
                "open": c.open_price,
                "high": c.high_price,
                "low": c.low_price,
                "close": c.close_price,
                "volume": c.volume,
            }
            for c in result.scalars().all()
        ]
