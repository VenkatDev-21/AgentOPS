"""FastAPI application factory and entry point.

Run locally:
    uvicorn app.main:app --reload --port 8000

Interactive API docs are served at /docs (disabled in production).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.db.session import init_db, session_scope
from app.middleware.request_context import RequestContextMiddleware
from app.services.organization_service import bootstrap_first_admin, bootstrap_identity

settings = get_settings()
configure_logging(settings.debug)
logger = get_logger("agentops.startup")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings.validate_runtime()
    if not settings.is_production:
        # Convenience for local development and tests: keep the schema current
        # without requiring a manual Alembic step. Production always migrates.
        init_db()
    with session_scope() as db:
        bootstrap_identity(db)
        # No-op unless BOOTSTRAP_ADMIN_EMAIL/PASSWORD are set and no user exists
        # yet; the only supported way to create the first administrator on a
        # platform that offers no shell (see docs/RENDER_DEPLOYMENT.md).
        bootstrap_first_admin(db)
    logger.info(
        "application_startup",
        extra={"ctx": {"env": settings.app_env, "version": settings.app_version}},
    )
    try:
        yield
    finally:
        logger.info("application_shutdown")


def create_app() -> FastAPI:
    is_prod = settings.is_production
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Autonomous AI incident investigation and response platform. "
            "Multi-agent investigations with evidence traceability, human approval "
            "and simulated remediation."
        ),
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
        lifespan=lifespan,
    )

    # Middleware runs in reverse registration order: CORS must be outermost
    # so that pre-flight responses also receive CORS headers.
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "X-Process-Time-Ms"],
        max_age=600,
    )

    register_exception_handlers(app)

    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/health", tags=["health"], summary="Liveness probe (root)")
    async def root_health() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name, "version": settings.app_version}

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse(url="/docs" if not is_prod else "/health")

    return app


app = create_app()
