from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import (
    create_signal,
    get_session,
    get_signal,
    get_signals,
    update_signal_status,
)

router = APIRouter(prefix="/signals", tags=["signals"])


class SignalCreate(BaseModel):
    ticket: str = Field(..., min_length=1, max_length=64)
    symbol: str = Field(..., min_length=1, max_length=20)
    direction: str = Field(..., pattern="^(BUY|SELL|WAIT)$")
    entry_price: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    take_profit_1: float = Field(..., gt=0)
    take_profit_2: float | None = Field(None, gt=0)
    lot_size: float = Field(default=0.01, gt=0)
    source: str = Field(..., min_length=1, max_length=30)
    confidence: int = Field(default=0, ge=0, le=100)
    timeframe: str = Field(..., min_length=1, max_length=10)
    ai_reasoning: str | None = None
    meta_data: dict[str, Any] | None = None


class SignalUpdate(BaseModel):
    status: str | None = Field(None, pattern="^(OPEN|TP1_HIT|TP2_HIT|SL_HIT|CLOSED|CANCELLED)$")
    grade: str | None = Field(None, pattern="^(TP1|TP2|SL|BE|OPEN)$")
    grade_r: float | None = None
    max_favorable_r: float | None = None
    max_adverse_r: float | None = None


class SignalResponse(BaseModel):
    id: int
    ticket: str
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float | None
    lot_size: float
    status: str
    source: str
    confidence: int
    timeframe: str
    ai_reasoning: str | None
    meta_data: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    grade: str | None
    grade_r: float | None
    max_favorable_r: float | None
    max_adverse_r: float | None
    graded_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class PaginatedSignals(BaseModel):
    items: list[SignalResponse]
    total: int
    limit: int
    offset: int


@router.post("", response_model=SignalResponse, status_code=status.HTTP_201_CREATED)
async def create_signal_endpoint(
    signal_data: SignalCreate,
    session: AsyncSession = Depends(get_session),
) -> SignalResponse:
    """Create a new signal."""
    # Check for duplicate ticket
    existing = await get_signal(signal_data.ticket)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Signal with ticket '{signal_data.ticket}' already exists",
        )

    signal = await create_signal(
        ticket=signal_data.ticket,
        symbol=signal_data.symbol,
        direction=signal_data.direction,
        entry_price=signal_data.entry_price,
        stop_loss=signal_data.stop_loss,
        take_profit_1=signal_data.take_profit_1,
        take_profit_2=signal_data.take_profit_2,
        lot_size=signal_data.lot_size,
        source=signal_data.source,
        confidence=signal_data.confidence,
        timeframe=signal_data.timeframe,
        ai_reasoning=signal_data.ai_reasoning,
        meta_data=signal_data.meta_data,
    )
    return SignalResponse.model_validate(signal)


@router.get("", response_model=PaginatedSignals)
async def list_signals(
    symbol: str | None = Query(None, description="Filter by symbol"),
    status: str | None = Query(None, description="Filter by status"),
    source: str | None = Query(None, description="Filter by source"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    include_sim: bool = Query(False, description="Include SIM tickets"),
    session: AsyncSession = Depends(get_session),
) -> PaginatedSignals:
    """List signals with pagination and filters."""
    signals = await get_signals(
        symbol=symbol,
        status=status,
        source=source,
        limit=limit,
        offset=offset,
        include_sim=include_sim,
    )

    # Get total count
    from app.database import Signal as SignalModel

    query = select(func.count()).select_from(SignalModel)
    if symbol:
        query = query.where(SignalModel.symbol == symbol)
    if status:
        query = query.where(SignalModel.status == status)
    if source:
        query = query.where(SignalModel.source == source)
    if not include_sim:
        query = query.where(~SignalModel.ticket.like("SIM-%"))

    total_result = await session.execute(query)
    total = total_result.scalar_one()

    return PaginatedSignals(
        items=[SignalResponse.model_validate(s) for s in signals],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{ticket}", response_model=SignalResponse)
async def get_signal_endpoint(
    ticket: str,
    session: AsyncSession = Depends(get_session),
) -> SignalResponse:
    """Get a single signal by ticket."""
    signal = await get_signal(ticket)
    if not signal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Signal with ticket '{ticket}' not found",
        )
    return SignalResponse.model_validate(signal)


@router.patch("/{ticket}", response_model=SignalResponse)
async def update_signal(
    ticket: str,
    update_data: SignalUpdate,
    session: AsyncSession = Depends(get_session),
) -> SignalResponse:
    """Update signal status and grading."""
    signal = await update_signal_status(
        ticket=ticket,
        status=update_data.status,
        grade=update_data.grade,
        grade_r=update_data.grade_r,
        max_favorable_r=update_data.max_favorable_r,
        max_adverse_r=update_data.max_adverse_r,
    )
    if not signal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Signal with ticket '{ticket}' not found",
        )
    return SignalResponse.model_validate(signal)


@router.get("/stats/summary")
async def signals_summary(
    include_sim: bool = Query(False),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get signal statistics summary."""
    from app.database import Signal as SignalModel

    query = select(
        SignalModel.status,
        func.count(SignalModel.id).label("count"),
    ).group_by(SignalModel.status)

    if not include_sim:
        query = query.where(~SignalModel.ticket.like("SIM-%"))

    result = await session.execute(query)
    status_counts = {row.status: row.count for row in result.all()}

    total_query = select(func.count(SignalModel.id))
    if not include_sim:
        total_query = total_query.where(~SignalModel.ticket.like("SIM-%"))
    total_result = await session.execute(total_query)
    total = total_result.scalar_one()

    return {
        "total": total,
        "by_status": status_counts,
        "open": status_counts.get("OPEN", 0),
        "closed": sum(c for s, c in status_counts.items() if s != "OPEN"),
    }
