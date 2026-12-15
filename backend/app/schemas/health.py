"""Response schemas for health and readiness endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ComponentHealth(BaseModel):
    status: str = Field(description="ok | degraded | down | not_configured")
    detail: str | None = None
    latency_ms: float | None = None


class HealthResponse(BaseModel):
    status: str = Field(description="ok | degraded")
    service: str
    version: str
    environment: str
    uptime_seconds: float
    timestamp: datetime
    components: dict[str, ComponentHealth]


class LivenessResponse(BaseModel):
    status: str = "ok"
    timestamp: datetime
