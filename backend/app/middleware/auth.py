from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable

from fastapi import Header, HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from app.config import settings


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return authorization.strip()


def _key_matches(candidate: str, configured_keys: list[str]) -> bool:
    return any(hmac.compare_digest(candidate, valid) for valid in configured_keys)


def _unauthorized_response(detail: str) -> JSONResponse:
    """401 response for the middleware.

    Raised HTTPExceptions do not pass through FastAPI's exception handlers
    when raised inside BaseHTTPMiddleware, so we return the response
    directly instead of raising.
    """
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"error": {"code": 401, "message": detail, "type": "http_error"}},
        headers={"WWW-Authenticate": "Bearer"},
    )


class APIKeyMiddleware(BaseHTTPMiddleware):
    """Middleware to validate API keys for protected endpoints."""

    # Endpoints that don't require API-key header authentication
    PUBLIC_PATHS = {
        "/health",
        "/health/db",
        "/health/ready",
        "/health/live",
        "/settings/public",
        "/docs",
        "/redoc",
        "/openapi.json",
        # Legacy MT5 EA webhooks authenticate via body secret (_check_webhook_secret)
        "/api/health",
        "/api/mt5-feed",
        "/api/ea-webhook",
    }

    # Path prefixes that are public
    PUBLIC_PREFIXES = {
        "/health",
        "/settings/public",
    }

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # Check if path is public
        path = request.url.path

        # Skip auth for public paths
        if path in self.PUBLIC_PATHS:
            return await call_next(request)

        for prefix in self.PUBLIC_PREFIXES:
            if path.startswith(prefix):
                return await call_next(request)

        # Check for API key
        api_key = request.headers.get("X-API-Key") or _extract_bearer_token(request.headers.get("Authorization"))

        if not api_key:
            # No key at all: in development, let the request through so the
            # local dashboard works without configuration.
            if settings.is_development and not settings.api_keys_list:
                request.state.api_key = ""
                return await call_next(request)
            return _unauthorized_response("API key required")

        # Validate API key
        if not await self.validate_api_key(api_key):
            return _unauthorized_response("Invalid API key")

        # Add API key to request state for downstream use
        request.state.api_key = api_key
        return await call_next(request)

    async def validate_api_key(self, api_key: str) -> bool:
        """Validate API key against configured keys (timing-safe)."""
        if not settings.api_keys_list:
            # No keys configured - allow in development only
            return settings.is_development

        return _key_matches(api_key, settings.api_keys_list)


# Dependency for explicit auth checking
async def require_api_key(
    authorization: str | None = Header(None),
    x_api_key: str | None = Header(None),
) -> str:
    """Dependency to require valid API key."""
    api_key = x_api_key or _extract_bearer_token(authorization)

    if not api_key:
        if settings.is_development and not settings.api_keys_list:
            return ""
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not settings.api_keys_list:
        if settings.is_development:
            return api_key
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API keys not configured",
        )

    if not _key_matches(api_key, settings.api_keys_list):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )

    return api_key


async def optional_api_key(
    authorization: str | None = Header(None),
    x_api_key: str | None = Header(None),
) -> str | None:
    """Optional API key - returns None if not provided."""
    api_key = x_api_key or (authorization.replace("Bearer ", "") if authorization else None)

    if not api_key:
        return None

    if not settings.api_keys_list:
        if settings.is_development:
            return api_key
        return None

    if api_key not in settings.api_keys_list:
        return None

    return api_key
