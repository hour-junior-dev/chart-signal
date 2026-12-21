from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import (
    get_all_settings,
    get_session,
    get_setting,
    session_scope,
    set_setting,
)
from app.middleware.auth import require_api_key

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingCreate(BaseModel):
    key: str = Field(..., min_length=1, max_length=100)
    value: str
    description: str | None = None


class SettingUpdate(BaseModel):
    value: str
    description: str | None = None


class SettingResponse(BaseModel):
    key: str
    value: str
    description: str | None
    updated_at: str  # ISO format datetime


class SettingsResponse(BaseModel):
    settings: dict[str, str]


# Public settings that can be read without auth
PUBLIC_SETTINGS = {
    "scan_interval_seconds",
    "scan_symbols",
    "scan_timeframes",
    "mt5_sim_mode",
    "default_lot_size",
    "default_confidence_threshold",
    "risk_per_trade_percent",
    "max_open_trades",
    "timezone",
    "theme",
    "language",
}


# Admin-only settings (require authentication)
ADMIN_SETTINGS = {
    "database_url",
    "secret_key",
    "gemini_api_key",
    "oanda_api_key",
    "oanda_account_id",
    "swissquote_token",
    "binance_api_key",
    "binance_api_secret",
    "mt5_webhook_secret",
    "redis_url",
    "celery_broker_url",
    "celery_result_backend",
    "sentry_dsn",
    "api_keys",  # Comma-separated list of valid API keys
}


def _is_sensitive_key(key: str) -> bool:
    low = key.lower()
    return key in ADMIN_SETTINGS or any(secret in low for secret in ("key", "secret", "token", "password", "dsn"))


@router.get("", response_model=SettingsResponse, dependencies=[Depends(require_api_key)])
async def get_all_settings_endpoint(
    include_secrets: bool = False,
    session: AsyncSession = Depends(get_session),
) -> SettingsResponse:
    """Get all settings (secrets masked by default)."""
    all_settings = await get_all_settings()

    if not include_secrets:
        # Mask sensitive values
        masked = {}
        for key, value in all_settings.items():
            if _is_sensitive_key(key):
                masked[key] = "***MASKED***" if value else ""
            else:
                masked[key] = value
        return SettingsResponse(settings=masked)

    return SettingsResponse(settings=all_settings)


@router.get("/public", response_model=SettingsResponse)
async def get_public_settings(
    session: AsyncSession = Depends(get_session),
) -> SettingsResponse:
    """Get public settings (no auth required)."""
    all_settings = await get_all_settings()
    public = {k: v for k, v in all_settings.items() if k in PUBLIC_SETTINGS}
    return SettingsResponse(settings=public)


@router.get("/{key}", dependencies=[Depends(require_api_key)])
async def get_setting_endpoint(
    key: str,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get a single setting by key."""
    value = await get_setting(key)
    if value is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Setting '{key}' not found",
        )

    # Mask if sensitive
    masked = False
    if _is_sensitive_key(key):
        masked = True
        display_value = "***MASKED***" if value else ""
    else:
        display_value = value

    return {
        "key": key,
        "value": display_value,
        "masked": masked,
    }


@router.post(
    "", response_model=SettingResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)]
)
async def create_setting(
    setting: SettingCreate,
    session: AsyncSession = Depends(get_session),
) -> SettingResponse:
    """Create a new setting."""
    saved = await set_setting(setting.key, setting.value, setting.description)
    display_val = "***MASKED***" if (_is_sensitive_key(saved.key) and saved.value) else saved.value
    return SettingResponse(
        key=saved.key,
        value=display_val,
        description=saved.description,
        updated_at=saved.updated_at.isoformat() if saved.updated_at else "",
    )


@router.put("/{key}", response_model=SettingResponse, dependencies=[Depends(require_api_key)])
async def update_setting(
    key: str,
    setting: SettingUpdate,
    session: AsyncSession = Depends(get_session),
) -> SettingResponse:
    """Update an existing setting."""
    # Check if setting exists
    existing = await get_setting(key)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Setting '{key}' not found",
        )

    saved = await set_setting(key, setting.value, setting.description)
    display_val = "***MASKED***" if (_is_sensitive_key(saved.key) and saved.value) else saved.value
    return SettingResponse(
        key=saved.key,
        value=display_val,
        description=saved.description,
        updated_at=saved.updated_at.isoformat() if saved.updated_at else "",
    )


@router.delete("/{key}", dependencies=[Depends(require_api_key)])
async def delete_setting(
    key: str,
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Delete a setting."""
    # Check if setting exists
    existing = await get_setting(key)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Setting '{key}' not found",
        )

    # Don't allow deleting critical settings
    if key in ADMIN_SETTINGS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Cannot delete critical setting '{key}'",
        )

    async with session_scope() as db:
        from sqlalchemy import delete

        from app.database import SettingsModel

        await db.execute(delete(SettingsModel).where(SettingsModel.key == key))

    return {"message": f"Setting '{key}' deleted"}


@router.post("/reload", dependencies=[Depends(require_api_key)])
async def reload_settings() -> dict[str, str]:
    """Trigger settings reload (clears cached Settings instance)."""
    get_settings.cache_clear()
    return {"message": "Settings cache cleared; new values will be read on next get_settings() call."}
