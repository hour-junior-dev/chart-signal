from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import (
    TrackRecordSnapshot,
    compute_track_record,
    get_session,
    save_track_record_snapshot,
)

router = APIRouter(prefix="/track-record", tags=["track-record"])


class TrackRecordResponse(BaseModel):
    total_trades: int
    wins: int
    losses: int
    breakeven: int
    win_rate: float
    profit_factor: float | None
    total_r: float
    avg_r: float
    max_drawdown_r: float
    expectancy: float
    breakdown_by_symbol: dict[str, Any]
    breakdown_by_source: dict[str, Any]
    breakdown_by_hour: dict[str, Any]
    breakdown_by_grade: dict[str, Any]
    equity_curve: list[float]


class SnapshotResponse(BaseModel):
    id: int
    period: str
    period_start: datetime
    period_end: datetime
    total_trades: int
    wins: int
    losses: int
    win_rate: float
    profit_factor: float | None
    total_r: float
    avg_r: float
    max_drawdown_r: float
    expectancy: float
    breakdown_by_symbol: dict[str, Any] | None
    breakdown_by_source: dict[str, Any] | None
    breakdown_by_hour: dict[str, Any] | None
    breakdown_by_grade: dict[str, Any] | None
    equity_curve: list[float] | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PaginatedSnapshots(BaseModel):
    items: list[SnapshotResponse]
    total: int
    limit: int
    offset: int


@router.get("", response_model=TrackRecordResponse)
async def get_track_record(
    period: str = Query("all", pattern="^(daily|weekly|monthly|all)$"),
    days: int = Query(30, ge=1, le=365, description="Days back for period calculation"),
    include_sim: bool = Query(False),
    session: AsyncSession = Depends(get_session),
) -> TrackRecordResponse:
    """Get computed track record metrics."""
    end_date = datetime.now()

    if period == "daily":
        start_date = end_date - timedelta(days=1)
    elif period == "weekly":
        start_date = end_date - timedelta(weeks=1)
    elif period == "monthly":
        start_date = end_date - timedelta(days=30)
    else:  # all
        start_date = end_date - timedelta(days=days)

    data = await compute_track_record(
        period=period,
        start_date=start_date,
        end_date=end_date,
        include_sim=include_sim,
    )
    return TrackRecordResponse(**data)


@router.post("/snapshot", response_model=SnapshotResponse)
async def create_snapshot(
    period: str = Query(..., pattern="^(daily|weekly|monthly|all)$"),
    days: int = Query(30, ge=1, le=365),
    include_sim: bool = Query(False),
    session: AsyncSession = Depends(get_session),
) -> SnapshotResponse:
    """Create a track record snapshot for historical comparison."""
    end_date = datetime.now()

    if period == "daily":
        start_date = end_date - timedelta(days=1)
    elif period == "weekly":
        start_date = end_date - timedelta(weeks=1)
    elif period == "monthly":
        start_date = end_date - timedelta(days=30)
    else:
        start_date = end_date - timedelta(days=days)

    data = await compute_track_record(
        period=period,
        start_date=start_date,
        end_date=end_date,
        include_sim=include_sim,
    )

    snapshot = await save_track_record_snapshot(data, period, start_date, end_date)
    return SnapshotResponse.model_validate(snapshot)


@router.get("/snapshots", response_model=PaginatedSnapshots)
async def list_snapshots(
    period: str | None = Query(None, pattern="^(daily|weekly|monthly|all)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> PaginatedSnapshots:
    """List historical track record snapshots."""
    query = select(TrackRecordSnapshot).order_by(desc(TrackRecordSnapshot.created_at))

    if period:
        query = query.where(TrackRecordSnapshot.period == period)

    query = query.limit(limit).offset(offset)
    result = await session.execute(query)
    snapshots = list(result.scalars().all())

    # Total count
    from sqlalchemy import func

    count_query = select(func.count()).select_from(TrackRecordSnapshot)
    if period:
        count_query = count_query.where(TrackRecordSnapshot.period == period)
    total_result = await session.execute(count_query)
    total = total_result.scalar_one()

    return PaginatedSnapshots(
        items=[SnapshotResponse.model_validate(s) for s in snapshots],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/equity-curve")
async def get_equity_curve(
    period: str = Query("all", pattern="^(daily|weekly|monthly|all)$"),
    days: int = Query(30, ge=1, le=365),
    include_sim: bool = Query(False),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get equity curve data for charting."""
    end_date = datetime.now()

    if period == "daily":
        start_date = end_date - timedelta(days=1)
    elif period == "weekly":
        start_date = end_date - timedelta(weeks=1)
    elif period == "monthly":
        start_date = end_date - timedelta(days=30)
    else:
        start_date = end_date - timedelta(days=days)

    data = await compute_track_record(
        period=period,
        start_date=start_date,
        end_date=end_date,
        include_sim=include_sim,
    )

    return {
        "equity_curve": data["equity_curve"],
        "total_r": data["total_r"],
        "max_drawdown_r": data["max_drawdown_r"],
        "period": period,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
    }
