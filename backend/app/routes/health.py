from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings, settings
from app.database import get_session

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def health_check() -> dict[str, Any]:
    """Basic health check endpoint."""
    return {
        "status": "ok",
        "service": "ai-signal",
        "version": "1.0.0",
        "environment": settings.app_env,
    }


@router.get("/db")
async def health_db(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Database health check."""
    try:
        await session.execute(text("SELECT 1"))
        db_status = "healthy"
    except Exception as e:
        db_status = f"unhealthy: {str(e)}"

    return {
        "database": db_status,
        "database_url": settings.database_url.split("@")[-1] if "@" in settings.database_url else settings.database_url,
    }


@router.get("/ready")
async def readiness_check(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Kubernetes-style readiness probe."""
    checks = {}

    # Database
    try:
        await session.execute(text("SELECT 1"))
        checks["database"] = "ready"
    except Exception as e:
        checks["database"] = f"not ready: {e}"

    # Configuration
    try:
        _ = get_settings()
        checks["config"] = "ready"
    except Exception as e:
        checks["config"] = f"not ready: {e}"

    all_ready = all(v == "ready" for v in checks.values())

    return {
        "ready": all_ready,
        "checks": checks,
    }


@router.get("/live")
async def liveness_check() -> dict[str, str]:
    """Kubernetes-style liveness probe."""
    return {"status": "alive"}
