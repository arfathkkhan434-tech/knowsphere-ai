"""Consistent error responses: {"error": {"code", "message", "details"}}."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class AppError(Exception):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "bad_request"

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(AppError):
    status_code, code = status.HTTP_404_NOT_FOUND, "not_found"


class PermissionDeniedError(AppError):
    status_code, code = status.HTTP_403_FORBIDDEN, "forbidden"


class AuthError(AppError):
    status_code, code = status.HTTP_401_UNAUTHORIZED, "unauthorized"


class ConflictError(AppError):
    status_code, code = status.HTTP_409_CONFLICT, "conflict"


class ValidationFailedError(AppError):
    status_code, code = 422, "validation_error"


class RateLimitError(AppError):
    status_code, code = status.HTTP_429_TOO_MANY_REQUESTS, "rate_limited"


class ConfigurationError(AppError):
    status_code, code = status.HTTP_503_SERVICE_UNAVAILABLE, "not_configured"


def _body(code: str, message: str, details=None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        headers = {"WWW-Authenticate": "Bearer"} if isinstance(exc, AuthError) else None
        return JSONResponse(
            _body(exc.code, exc.message, exc.details), status_code=exc.status_code, headers=headers
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException):
        return JSONResponse(
            _body("http_error", str(exc.detail)), status_code=exc.status_code
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        errors = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg", "")} for e in exc.errors()
        ]
        return JSONResponse(
            _body("validation_error", "Request validation failed.", {"errors": errors}),
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        logger.exception("Unhandled error: %s", type(exc).__name__)
        return JSONResponse(
            _body("internal_error", "An unexpected error occurred."),
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
