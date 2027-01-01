from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.dependencies import build_container
from app.api.v1.envelope import (
    app_error_handler,
    unhandled_error_handler,
    validation_error_handler,
)
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, correlation_id_var, get_logger, request_id_var

logger = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        container = await build_container(settings)
        app.state.container = container
        logger.info("phase3_runtime", cache_backend=container.cache.backend_name)
        if not settings.encryption_key and settings.kms_provider != "external":
            logger.warning(
                "ephemeral_encryption_key",
                message="No BUILDWISE_ENCRYPTION_KEY set; generated a process-local key. "
                        "Stored BYOAI credentials will not decrypt after restart.",
            )
        try:
            yield
        finally:
            await container.aclose()

    app = FastAPI(
        title="BuildWise AI API",
        version="0.3.0-phase3",
        description="Dual AI provider architecture (BYOAI + BuildWise-Managed AI) and deterministic construction intelligence for Pakistan.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Request-Id", "X-Correlation-Id"],
        )
    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_error_handler)  # type: ignore[arg-type]

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        correlation_id = request.headers.get("x-correlation-id") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        request.state.correlation_id = correlation_id
        request_id_var.set(request_id)
        correlation_id_var.set(correlation_id)
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Correlation-Id"] = correlation_id
        return response

    app.include_router(api_router)

    @app.get("/health", tags=["system"])
    async def health():
        return {
            "status": "ok",
            "environment": settings.environment,
            "version": "0.3.0-phase3",
        }

    return app


app = create_app()
