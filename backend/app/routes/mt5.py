from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import create_signal, get_session, get_signal

router = APIRouter(prefix="/mt5", tags=["mt5"])


class MT5SignalPayload(BaseModel):
    ticket: str = Field(..., min_length=1, max_length=64)
    symbol: str = Field(..., min_length=1, max_length=20)
    direction: str = Field(..., pattern="^(BUY|SELL)$")
    entry_price: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    take_profit_1: float = Field(..., gt=0)
    take_profit_2: float | None = Field(None, gt=0)
    lot_size: float = Field(default=0.01, gt=0)
    strategy: str = Field(..., min_length=1, max_length=30)  # SMC_ICT_v8, Active_Scalper_v8 (legacy v6/v3 supported)
    confidence: int = Field(default=80, ge=0, le=100)
    timeframe: str = Field(..., min_length=1, max_length=10)
    timestamp: datetime
    meta_data: dict[str, Any] | None = None


class MT5SignalResponse(BaseModel):
    ticket: str
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float | None
    lot_size: float
    strategy: str
    confidence: int
    timeframe: str
    timestamp: datetime
    status: str
    meta_data: dict[str, Any] | None


class MT5AccountInfo(BaseModel):
    login: int
    server: str
    balance: float
    equity: float
    margin: float
    free_margin: float
    margin_level: float
    currency: str
    leverage: int
    company: str | None = None


class MT5Position(BaseModel):
    ticket: int
    symbol: str
    type: int  # 0=BUY, 1=SELL
    volume: float
    price_open: float
    sl: float
    tp: float
    price_current: float
    profit: float
    swap: float
    comment: str | None = None
    magic: int
    time_setup: datetime
    time_update: datetime | None = None


class MT5WebhookResponse(BaseModel):
    success: bool
    message: str
    signal_id: int | None = None


# Strategy name mapping (v8 active VPS lineup + legacy v6/v3 compatibility)
STRATEGY_SOURCE_MAP = {
    "SMC_ICT_v8": "SMC_ICT_v8",
    "Active_Scalper_v8": "Active_Scalper_v8",
    "SMC v8": "SMC_ICT_v8",
    "Active Scalper v8": "Active_Scalper_v8",
    "SMC_ICT_v6": "SMC_ICT_v6",
    "Active_Scalper_v6": "Active_Scalper_v6",
    "M1_Fast_v3": "M1_Fast_v3",
    "SMC v6": "SMC_ICT_v6",
    "Active Scalper v6": "Active_Scalper_v6",
    "M1 Fast v3": "M1_Fast_v3",
}


def verify_mt5_webhook(request: Request, payload: bytes) -> bool:
    """Verify MT5 webhook HMAC signature (fail-closed outside development)."""
    if not settings.mt5_webhook_secret:
        return settings.is_development

    import hashlib
    import hmac

    signature = request.headers.get("X-MT5-Signature", "")
    if not signature:
        return False

    expected = hmac.new(
        settings.mt5_webhook_secret.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(signature, expected)


@router.post("/webhook/signal", response_model=MT5WebhookResponse)
async def mt5_signal_webhook(
    request: Request,
    payload: MT5SignalPayload,
    session: AsyncSession = Depends(get_session),
) -> MT5WebhookResponse:
    """Receive signal from MT5 EA bridge."""
    # Verify HMAC signature
    body = await request.body()
    if not verify_mt5_webhook(request, body):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    # Map strategy to source
    source = STRATEGY_SOURCE_MAP.get(payload.strategy, payload.strategy)

    # Create signal with SIM prefix for MT5 demo/sim signals
    ticket = payload.ticket
    if not ticket.startswith("SIM-") and settings.mt5_sim_mode:
        ticket = f"SIM-{ticket}"

    # Check for duplicate
    existing = await get_signal(ticket)
    if existing:
        return MT5WebhookResponse(
            success=True,
            message=f"Signal {ticket} already exists",
            signal_id=existing.id,
        )

    signal = await create_signal(
        ticket=ticket,
        symbol=payload.symbol,
        direction=payload.direction,
        entry_price=payload.entry_price,
        stop_loss=payload.stop_loss,
        take_profit_1=payload.take_profit_1,
        take_profit_2=payload.take_profit_2,
        lot_size=payload.lot_size,
        source=source,
        confidence=payload.confidence,
        timeframe=payload.timeframe,
        ai_reasoning=None,
        meta_data={
            "mt5_strategy": payload.strategy,
            "mt5_timestamp": payload.timestamp.isoformat(),
            **(payload.meta_data or {}),
        },
    )

    return MT5WebhookResponse(
        success=True,
        message="Signal received",
        signal_id=signal.id,
    )


@router.post("/webhook/account", response_model=dict[str, Any])
async def mt5_account_webhook(
    request: Request,
    account: MT5AccountInfo,
) -> dict[str, Any]:
    """Receive account info from MT5 EA."""
    body = await request.body()
    if not verify_mt5_webhook(request, body):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    # Store account info in settings/cache for dashboard
    from app.database import set_setting

    await set_setting("mt5_account_info", account.model_dump_json())
    await set_setting("mt5_account_updated", datetime.now(UTC).isoformat())

    return {"success": True, "message": "Account info updated"}


@router.post("/webhook/positions", response_model=dict[str, Any])
async def mt5_positions_webhook(
    request: Request,
    positions: list[MT5Position],
) -> dict[str, Any]:
    """Receive open positions from MT5 EA."""
    body = await request.body()
    if not verify_mt5_webhook(request, body):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    # Store positions for dashboard / position tracking
    from app.database import set_setting

    await set_setting("mt5_positions", json.dumps([p.model_dump(mode="json") for p in positions]))
    await set_setting("mt5_positions_updated", datetime.now(UTC).isoformat())

    return {"success": True, "message": f"Received {len(positions)} positions", "count": len(positions)}


@router.get("/account", response_model=MT5AccountInfo | None)
async def get_mt5_account() -> MT5AccountInfo | None:
    """Get latest MT5 account info."""
    from app.database import get_setting

    data = await get_setting("mt5_account_info")
    if data:
        return MT5AccountInfo.model_validate_json(data)
    return None


@router.get("/positions", response_model=list[MT5Position])
async def get_mt5_positions() -> list[MT5Position]:
    """Get latest MT5 positions."""
    from app.database import get_setting

    data = await get_setting("mt5_positions")
    if data:
        return [MT5Position(**p) for p in json.loads(data)]
    return []


@router.get("/strategies")
async def get_mt5_strategies() -> dict[str, Any]:
    """Get configured MT5 strategies."""
    return {
        "strategies": list(STRATEGY_SOURCE_MAP.keys()),
        "sim_mode": settings.mt5_sim_mode,
    }


@router.get("/status")
async def mt5_status() -> dict[str, Any]:
    """Get MT5 bridge status."""
    from app.database import get_setting

    account_updated = await get_setting("mt5_account_updated")
    positions_updated = await get_setting("mt5_positions_updated")

    return {
        "connected": bool(account_updated),
        "account_updated": account_updated,
        "positions_updated": positions_updated,
        "sim_mode": settings.mt5_sim_mode,
        "webhook_secret_configured": bool(settings.mt5_webhook_secret),
    }
