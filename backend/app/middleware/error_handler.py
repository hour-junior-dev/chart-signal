from __future__ import annotations

import logging
import traceback
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

logger = logging.getLogger(__name__)

# Starlette's exception-handler registry is typed against the base Exception
# signature; handlers narrow the exception type via the registry key.
ExceptionHandler = Callable[[Request, Exception], Awaitable[Response]]


class ErrorHandler:
    """Centralized error handling for the application."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self._register_handlers()

    def _register_handlers(self) -> None:
        """Register all exception handlers."""
        self.app.add_exception_handler(
            StarletteHTTPException,
            self.http_exception_handler,  # type: ignore[arg-type]
        )
        self.app.add_exception_handler(
            RequestValidationError,
            self.validation_exception_handler,  # type: ignore[arg-type]
        )
        self.app.add_exception_handler(
            ValidationError,
            self.pydantic_validation_handler,  # type: ignore[arg-type]
        )
        self.app.add_exception_handler(
            IntegrityError,
            self.integrity_error_handler,  # type: ignore[arg-type]
        )
        self.app.add_exception_handler(
            OperationalError,
            self.operational_error_handler,  # type: ignore[arg-type]
        )
        self.app.add_exception_handler(Exception, self.unhandled_exception_handler)

    async def http_exception_handler(self, request: Request, exc: StarletteHTTPException) -> JSONResponse:
        """Handle HTTP exceptions (4xx, 5xx)."""
        logger.warning(f"HTTP {exc.status_code}: {exc.detail} | Path: {request.url.path} | Method: {request.method}")
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.status_code,
                    "message": exc.detail,
                    "type": "http_error",
                }
            },
            headers=exc.headers,
        )

    async def validation_exception_handler(self, request: Request, exc: RequestValidationError) -> JSONResponse:
        """Handle FastAPI request validation errors."""
        errors = []
        for error in exc.errors():
            loc = " -> ".join(str(x) for x in error["loc"])
            errors.append(
                {
                    "field": loc,
                    "message": error["msg"],
                    "type": error["type"],
                }
            )

        logger.warning(f"Validation error: {errors} | Path: {request.url.path} | Method: {request.method}")
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": 422,
                    "message": "Validation failed",
                    "type": "validation_error",
                    "details": errors,
                }
            },
        )

    async def pydantic_validation_handler(self, request: Request, exc: ValidationError) -> JSONResponse:
        """Handle Pydantic validation errors."""
        errors = []
        for error in exc.errors():
            loc = " -> ".join(str(x) for x in error["loc"])
            errors.append(
                {
                    "field": loc,
                    "message": error["msg"],
                    "type": error["type"],
                }
            )

        logger.warning(f"Pydantic validation error: {errors}")
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": 422,
                    "message": "Data validation failed",
                    "type": "validation_error",
                    "details": errors,
                }
            },
        )

    async def integrity_error_handler(self, request: Request, exc: IntegrityError) -> JSONResponse:
        """Handle database integrity errors (unique constraints, foreign keys)."""
        error_msg = str(exc.orig) if exc.orig else str(exc)

        logger.error(f"Integrity error: {error_msg} | Path: {request.url.path} | Method: {request.method}")

        # Provide user-friendly messages for common integrity errors
        if "unique constraint" in error_msg.lower() or "duplicate key" in error_msg.lower():
            message = "A record with this value already exists"
            if "ticket" in error_msg.lower():
                message = "Signal with this ticket already exists"
            elif "symbol" in error_msg.lower() and "timeframe" in error_msg.lower():
                message = "Candle for this symbol/timeframe/timestamp already exists"
        elif "foreign key" in error_msg.lower():
            message = "Referenced record does not exist"
        else:
            message = "Database integrity error"

        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "error": {
                    "code": 409,
                    "message": message,
                    "type": "integrity_error",
                }
            },
        )

    async def operational_error_handler(self, request: Request, exc: OperationalError) -> JSONResponse:
        """Handle database operational errors (connection issues, timeouts)."""
        error_msg = str(exc.orig) if exc.orig else str(exc)

        logger.error(f"Database operational error: {error_msg} | Path: {request.url.path} | Method: {request.method}")

        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error": {
                    "code": 503,
                    "message": "Database temporarily unavailable. Please try again.",
                    "type": "database_error",
                }
            },
        )

    async def unhandled_exception_handler(self, request: Request, exc: Exception) -> JSONResponse:
        """Handle all other unhandled exceptions."""
        # Log full traceback for debugging
        logger.error(
            f"Unhandled exception: {type(exc).__name__}: {exc} | "
            f"Path: {request.url.path} | Method: {request.method}\n"
            f"{traceback.format_exc()}"
        )

        # In production, don't expose internal error details
        from app.config import settings

        if settings.is_production:
            message = "An internal server error occurred"
            details = None
        else:
            message = f"{type(exc).__name__}: {str(exc)}"
            details = traceback.format_exc().split("\n")

        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": 500,
                    "message": message,
                    "type": "internal_error",
                    "details": details,
                }
            },
        )


def setup_error_handlers(app: FastAPI) -> None:
    """Setup error handlers for the FastAPI app."""
    ErrorHandler(app)
