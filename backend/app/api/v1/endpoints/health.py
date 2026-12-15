"""Health, liveness and readiness endpoints.

* ``/health``            – liveness probe used by hosting platforms.
* ``/api/v1/health``     – detailed component report for operators.
* ``/api/v1/health/ready`` – readiness probe (fails when a dependency is down).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

from fastapi import APIRouter, Response, status

from app.core.config import settings
from app.core.logging import get_logger
from app.schemas.health import ComponentHealth, HealthResponse, LivenessResponse

logger = get_logger(__name__)
router = APIRouter(tags=["health"])

_PROCESS_STARTED_AT = time.monotonic()


def _database_component() -> ComponentHealth:
    """Ping the database through the session module when it is configured."""
    try:
        from app.db.session import check_database
    except Exception:  # pragma: no cover - only before the DB layer exists
        return ComponentHealth(status="not_configured", detail="Database layer not initialised yet.")
    return check_database()


def _llm_component() -> ComponentHealth:
    provider = settings.llm_provider
    if provider == "mock":
        return ComponentHealth(status="ok", detail="Deterministic mock provider (offline mode).")
    if provider == "openai":
        # OpenAI has its own key/model: LLM_API_KEY belongs to the other providers.
        if not settings.openai_configured:
            return ComponentHealth(
                status="degraded",
                detail="LLM_PROVIDER=openai but OPENAI_API_KEY is not set.",
            )
        return ComponentHealth(
            status="ok", detail=f"Provider: openai, model: {settings.openai_model}"
        )
    if provider == "gemini":
        if not settings.gemini_configured:
            return ComponentHealth(
                status="degraded",
                detail="LLM_PROVIDER=gemini but LLM_API_KEY is not set.",
            )
        return ComponentHealth(
            status="ok", detail=f"Provider: gemini, model: {settings.llm_model}"
        )
    if provider == "ollama":
        # A local Ollama server needs no API key; reachability is not probed here.
        return ComponentHealth(
            status="ok", detail=f"Provider: ollama, model: {settings.llm_model}"
        )
    if not settings.llm_api_key:
        return ComponentHealth(status="degraded", detail="LLM provider configured without an API key.")
    return ComponentHealth(status="ok", detail=f"Provider: {provider}, model: {settings.llm_model}")


@router.get("/health", response_model=LivenessResponse, summary="Liveness probe")
async def liveness() -> LivenessResponse:
    return LivenessResponse(status="ok", timestamp=datetime.now(UTC))


@router.get("/health/ready", response_model=HealthResponse, summary="Readiness probe")
async def readiness(response: Response) -> HealthResponse:
    database = _database_component()
    components: dict[str, ComponentHealth] = {
        "database": database,
        "llm": _llm_component(),
    }
    healthy = database.status == "ok"
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if healthy else "degraded",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        uptime_seconds=round(time.monotonic() - _PROCESS_STARTED_AT, 3),
        timestamp=datetime.now(UTC),
        components=components,
    )
