from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable

from fastapi import Header, HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app.config import settings


class InMemoryRateLimiter:
    """In-memory rate limiter using sliding window.

    For production, replace with Redis-based rate limiter.
    """

    def __init__(self) -> None:
        self.requests: dict[str, deque[float]] = defaultdict(deque)
        self.cleanup_interval = 60  # seconds
        self.last_cleanup = time.time()

    def is_allowed(self, key: str, limit: int, window: int) -> tuple[bool, dict[str, str]]:
        """Check if request is allowed under rate limit.

        Returns:
            Tuple of (allowed, headers_dict)
        """
        now = time.time()

        # Periodic cleanup
        if now - self.last_cleanup > self.cleanup_interval:
            self._cleanup(now)
            self.last_cleanup = now

        # Get request timestamps for this key
        timestamps = self.requests[key]

        # Remove expired timestamps
        cutoff = now - window
        while timestamps and timestamps[0] < cutoff:
            timestamps.popleft()

        # Check limit
        current_count = len(timestamps)
        if current_count >= limit:
            # Rate limited
            retry_after = int(timestamps[0] + window - now) + 1
            return False, {
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(int(now + retry_after)),
                "Retry-After": str(retry_after),
            }

        # Allow request
        timestamps.append(now)
        remaining = limit - current_count - 1
        return True, {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Reset": str(int(now + window)),
        }

    def _cleanup(self, now: float) -> None:
        """Remove expired entries."""
        cutoff = now - max(settings.rate_limit_window_seconds, 3600)  # At least 1 hour
        keys_to_delete = []
        for key, timestamps in self.requests.items():
            # Remove old timestamps
            while timestamps and timestamps[0] < cutoff:
                timestamps.popleft()
            if not timestamps:
                keys_to_delete.append(key)

        for key in keys_to_delete:
            del self.requests[key]


# Global rate limiter instance (lazily created; process-wide singleton)
_rate_limiter: InMemoryRateLimiter | None = None


def get_rate_limiter() -> InMemoryRateLimiter:
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = InMemoryRateLimiter()
    return _rate_limiter


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Rate limiting middleware."""

    # Default limits (requests per window)
    DEFAULT_LIMIT = 100
    DEFAULT_WINDOW = 60  # seconds

    # Stricter limits for sensitive endpoints
    ENDPOINT_LIMITS = {
        "/auth/login": (5, 60),  # 5 per minute
        "/auth/register": (3, 300),  # 3 per 5 minutes
        "/auth/password-reset": (2, 300),  # 2 per 5 minutes
        "/mt5/webhook/signal": (30, 60),  # 30 per minute
        "/mt5/webhook/account": (10, 60),  # 10 per minute
        "/mt5/webhook/positions": (10, 60),  # 10 per minute
        "/scan/trigger": (10, 60),  # 10 per minute
        "/signals": (50, 60),  # 50 per minute for signal creation
        # Legacy /api paths (exact match). The EA bridge ticks frequently and
        # the desk polls live prices/candles, so keep these generous.
        "/api/mt5-feed": (600, 60),  # EA tick bridge — high frequency by design
        "/api/ea-webhook": (120, 60),  # EA open/close events
        "/api/price": (300, 60),  # desk live-price polling
        "/api/ticker": (300, 60),  # desk ticker polling
        "/api/candles": (200, 60),  # chart polling
        "/api/pulse": (120, 60),  # market pulse grid
        "/api/signals": (150, 60),  # signals list polling
        "/api/scan": (30, 60),  # manual/AI scans are heavier
        "/api/signals/grade-now": (20, 60),
        "/api/settings": (30, 60),
        "/api/telegram/test": (5, 60),
    }

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # Skip rate limiting for health checks
        if request.url.path.startswith("/health"):
            return await self._call_next(request, call_next)

        # Skip if rate limiting disabled
        if not settings.rate_limit_enabled:
            return await self._call_next(request, call_next)

        # Get client identifier
        client_ip = self.get_client_ip(request)
        api_key = request.headers.get("X-API-Key") or request.headers.get("Authorization", "").replace("Bearer ", "")

        # Use API key if available, otherwise IP
        identifier = api_key if api_key else f"ip:{client_ip}"

        # Get limits for this endpoint
        path = request.url.path
        limit, window = self.ENDPOINT_LIMITS.get(path, (self.DEFAULT_LIMIT, self.DEFAULT_WINDOW))

        # Check rate limit (per client + endpoint path so high-frequency feeds don't starve other routes)
        limiter = get_rate_limiter()
        allowed, headers = limiter.is_allowed(f"{identifier}:{path}", limit, window)

        if not allowed:
            return Response(
                content='{"detail": "Rate limit exceeded"}',
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers=headers,
                media_type="application/json",
            )

        # Process request
        response = await self._call_next(request, call_next)

        # Add rate limit headers
        for key, value in headers.items():
            response.headers[key] = value

        return response

    @staticmethod
    async def _call_next(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Invoke the next middleware with a typed wrapper."""
        return await call_next(request)

    def get_client_ip(self, request: Request) -> str:
        """Extract client IP from request."""
        # Check X-Forwarded-For header (for reverse proxy)
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()

        # Check X-Real-IP header
        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip

        # Fall back to client host
        if request.client:
            return request.client.host

        return "unknown"


# Dependency for explicit rate limiting
async def rate_limit(
    request: Request,
    limit: int = 100,
    window: int = 60,
    x_api_key: str | None = Header(None),
    authorization: str | None = Header(None),
) -> None:
    """Dependency to enforce rate limit on specific endpoints."""
    if not settings.rate_limit_enabled:
        return

    client_ip = request.client.host if request.client else "unknown"
    api_key = x_api_key or (authorization.replace("Bearer ", "") if authorization else None)
    identifier = api_key if api_key else f"ip:{client_ip}"

    limiter = get_rate_limiter()
    allowed, headers = limiter.is_allowed(identifier, limit, window)

    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers=headers,
        )
