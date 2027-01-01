from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.enums import ErrorCode, RecoveryAction
from app.core.errors import AppError
from app.core.logging import get_logger, request_id_var

logger = get_logger(__name__)


def meta(request: Request | None = None) -> dict[str, str]:
    return {"request_id": request_id_var.get() or (getattr(request.state, "request_id", "") if request else "")}


def success(data: Any, request: Request | None = None, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"data": jsonable_encoder(data), "meta": meta(request), "error": None},
    )


def error_response(
    *,
    code: str,
    message: str,
    status_code: int,
    recovery_action: str = RecoveryAction.NONE.value,
    details: dict[str, Any] | None = None,
    request: Request | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "data": None,
            "meta": meta(request),
            "error": {
                "code": code,
                "message": message,
                "recovery_action": recovery_action,
                "details": details or {},
            },
        },
    )


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return error_response(
        code=exc.code.value,
        message=exc.message,
        status_code=exc.status_code,
        recovery_action=exc.recovery_action.value,
        details=exc.details,
        request=request,
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    safe_errors = [
        {"loc": list(e.get("loc", [])), "msg": str(e.get("msg", ""))}
        for e in exc.errors()
        if not any("key" in str(part).lower() for part in e.get("loc", []))
    ]
    return error_response(
        code=ErrorCode.VALIDATION_ERROR.value,
        message="Request validation failed",
        status_code=422,
        details={"errors": safe_errors},
        request=request,
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled_error", error_type=type(exc).__name__, path=request.url.path)
    return error_response(
        code=ErrorCode.PROVIDER_RESPONSE_INVALID.value,
        message="An unexpected server error occurred",
        status_code=500,
        request=request,
    )
