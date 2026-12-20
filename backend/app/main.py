from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from app.config import settings
from app.database import close_db, init_db
from app.middleware.auth import APIKeyMiddleware
from app.middleware.error_handler import setup_error_handlers
from app.middleware.rate_limit import RateLimitMiddleware
from app.routes import health, legacy_api, mt5, scan, signals, track_record
from app.routes import settings as settings_routes
from app.services.auto_scanner import auto_scanner_loop
from app.services.grader import grader_loop

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager."""
    # Startup
    logger.info(f"Starting AI Signal API in {settings.app_env} mode")
    logger.info(
        f"Database: {settings.database_url.split('@')[-1] if '@' in settings.database_url else settings.database_url}"
    )

    try:
        await init_db()
        logger.info("Database initialized successfully")
    except Exception:
        logger.exception("Failed to initialize database")
        raise

    # Log configuration (without secrets)
    logger.info(f"Rate limiting: {'enabled' if settings.rate_limit_enabled else 'disabled'}")
    logger.info(f"API key configured: {bool(settings.api_key)}")

    # Background engines: signal grader + auto scanner (legacy stop_event pattern)
    stop_event = asyncio.Event()
    grader_task = asyncio.create_task(grader_loop(stop_event))
    scanner_task = asyncio.create_task(auto_scanner_loop(stop_event))

    yield

    # Shutdown
    logger.info("Shutting down AI Signal API")
    stop_event.set()
    grader_task.cancel()
    scanner_task.cancel()
    for task in (grader_task, scanner_task):
        try:
            await task
        except asyncio.CancelledError:
            pass
    await close_db()
    logger.info("Database connections closed")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="AI Signal API",
        description="Trading signal generation and track record API",
        version="1.0.0",
        docs_url="/docs" if settings.is_development else None,
        redoc_url="/redoc" if settings.is_development else None,
        openapi_url="/openapi.json" if settings.is_development else None,
        lifespan=lifespan,
    )

    # CORS middleware — include the legacy origins the old backend allowed
    # (Vite dev server + the MT5 bridge host/port the EA runs behind).
    legacy_cors_origins = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8088",
        "http://localhost:8088",
    ]
    cors_origins = list(dict.fromkeys([*settings.cors_origins, *legacy_cors_origins]))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-API-Key", "X-MT5-Signature"],
    )

    # Custom middleware (order matters - auth first, then rate limit, then error handling)
    app.add_middleware(APIKeyMiddleware)
    app.add_middleware(RateLimitMiddleware)
    setup_error_handlers(app)

    # Include routers
    app.include_router(health.router)
    app.include_router(signals.router)
    app.include_router(track_record.router)
    app.include_router(scan.router)
    app.include_router(mt5.router)
    app.include_router(settings_routes.router)

    # Legacy /api contract — the compiled MT5 EA (v1.10, immutable) and the
    # existing Vue frontend both speak this exact shape.
    app.include_router(legacy_api.router)

    # Custom OpenAPI schema
    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        openapi_schema = get_openapi(
            title="AI Signal API",
            version="1.0.0",
            description="Trading signal generation and track record API",
            routes=app.routes,
        )
        # Add security scheme
        openapi_schema["components"]["securitySchemes"] = {
            "ApiKeyAuth": {
                "type": "apiKey",
                "in": "header",
                "name": "X-API-Key",
                "description": "API key for authentication",
            },
            "BearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "API Key",
                "description": "API key as Bearer token",
            },
        }
        # Apply security globally
        openapi_schema["security"] = [{"ApiKeyAuth": []}, {"BearerAuth": []}]
        app.openapi_schema = openapi_schema
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]  # documented FastAPI pattern

    return app


# Create the app instance
app = create_app()


# For running with: uvicorn app.main:app --reload
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.is_development,
        log_level="info" if not settings.is_development else "debug",
    )
