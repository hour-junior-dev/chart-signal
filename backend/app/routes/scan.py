from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_candles, get_latest_candle, get_session, upsert_candle

router = APIRouter(prefix="/scan", tags=["scan"])


class CandleCreate(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=20)
    timeframe: str = Field(..., min_length=1, max_length=10)
    timestamp: datetime
    open_price: float = Field(..., gt=0)
    high_price: float = Field(..., gt=0)
    low_price: float = Field(..., gt=0)
    close_price: float = Field(..., gt=0)
    volume: float = Field(default=0, ge=0)
    source: str = Field(default="unknown", max_length=30)


class CandleResponse(BaseModel):
    id: int
    symbol: str
    timeframe: str
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    volume: float
    timestamp: datetime
    source: str

    model_config = ConfigDict(from_attributes=True)


class CandleListResponse(BaseModel):
    items: list[CandleResponse]
    symbol: str
    timeframe: str
    count: int


class ScanTriggerResponse(BaseModel):
    status: str
    message: str
    triggered_at: datetime


@router.post("/candles", response_model=CandleResponse, status_code=status.HTTP_201_CREATED)
async def create_candle(
    candle_data: CandleCreate,
    session: AsyncSession = Depends(get_session),
) -> CandleResponse:
    """Upsert a candle (create or update)."""
    candle = await upsert_candle(
        symbol=candle_data.symbol,
        timeframe=candle_data.timeframe,
        timestamp=candle_data.timestamp,
        open_price=candle_data.open_price,
        high_price=candle_data.high_price,
        low_price=candle_data.low_price,
        close_price=candle_data.close_price,
        volume=candle_data.volume,
        source=candle_data.source,
    )
    return CandleResponse.model_validate(candle)


@router.post("/candles/bulk", response_model=list[CandleResponse], status_code=status.HTTP_201_CREATED)
async def create_candles_bulk(
    candles: list[CandleCreate],
    session: AsyncSession = Depends(get_session),
) -> list[CandleResponse]:
    """Bulk upsert candles."""
    results = []
    for candle_data in candles:
        candle = await upsert_candle(
            symbol=candle_data.symbol,
            timeframe=candle_data.timeframe,
            timestamp=candle_data.timestamp,
            open_price=candle_data.open_price,
            high_price=candle_data.high_price,
            low_price=candle_data.low_price,
            close_price=candle_data.close_price,
            volume=candle_data.volume,
            source=candle_data.source,
        )
        results.append(CandleResponse.model_validate(candle))
    return results


@router.get("/candles/{symbol}/{timeframe}", response_model=CandleListResponse)
async def get_candles_endpoint(
    symbol: str,
    timeframe: str,
    limit: int = Query(500, ge=1, le=2000),
    start_time: datetime | None = Query(None),
    end_time: datetime | None = Query(None),
    session: AsyncSession = Depends(get_session),
) -> CandleListResponse:
    """Get candles for a symbol/timeframe."""
    candles = await get_candles(
        symbol=symbol,
        timeframe=timeframe,
        limit=limit,
        start_time=start_time,
        end_time=end_time,
    )
    return CandleListResponse(
        items=[CandleResponse.model_validate(c) for c in candles],
        symbol=symbol,
        timeframe=timeframe,
        count=len(candles),
    )


@router.get("/candles/{symbol}/{timeframe}/latest", response_model=CandleResponse | None)
async def get_latest_candle_endpoint(
    symbol: str,
    timeframe: str,
    session: AsyncSession = Depends(get_session),
) -> CandleResponse | None:
    """Get the latest candle for a symbol/timeframe."""
    candle = await get_latest_candle(symbol, timeframe)
    if not candle:
        return None
    return CandleResponse.model_validate(candle)


@router.post("/trigger", response_model=ScanTriggerResponse)
async def trigger_scan(
    symbols: list[str] = Query(default=["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"]),
    timeframes: list[str] = Query(default=["M5", "M15", "H1", "H4"]),
    source: str = Query(default="auto", pattern="^(auto|mt5|oanda|swissquote|binance)$"),
) -> ScanTriggerResponse:
    """Trigger a manual scan (will be queued to background worker)."""
    # This will be implemented with Celery task queue
    # For now, return accepted status
    return ScanTriggerResponse(
        status="accepted",
        message=f"Scan queued for {len(symbols)} symbols across {len(timeframes)} timeframes",
        triggered_at=datetime.now(),
    )


@router.get("/status")
async def scan_status() -> dict[str, Any]:
    """Get scanner status."""
    # This will be populated from Celery worker state / Redis
    return {
        "running": False,
        "last_run": None,
        "next_scheduled": None,
        "symbols_configured": settings.scan_symbols_list,
        "timeframes_configured": settings.scan_timeframes_list,
        "interval_seconds": settings.scan_interval_seconds,
    }


@router.get("/symbols")
async def get_scan_symbols() -> dict[str, list[str]]:
    """Get configured scan symbols."""
    return {
        "symbols": settings.scan_symbols_list,
        "timeframes": settings.scan_timeframes_list,
    }
