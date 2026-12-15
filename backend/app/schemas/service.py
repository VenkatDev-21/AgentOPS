"""Service registry, dependency graph and health check schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models.enums import ServiceEnvironment, ServiceStatus
from app.db.models.service import Service, ServiceDependency


def slugify(value: str) -> str:
    cleaned = [ch.lower() if ch.isalnum() else "-" for ch in value.strip()]
    slug = "".join(cleaned).strip("-")
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug[:60] or "service"


class ServiceBase(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=2000)
    environment: ServiceEnvironment = ServiceEnvironment.PRODUCTION
    endpoint: str | None = Field(default=None, max_length=500)
    health_check_path: str = Field(default="/health", max_length=200)
    owner_email: str | None = Field(default=None, max_length=255)
    team: str | None = Field(default=None, max_length=120)
    health_check_enabled: bool = True
    check_interval_seconds: int = Field(default=60, ge=15, le=3600)
    tags: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("health_check_path")
    @classmethod
    def _path_prefix(cls, value: str) -> str:
        path = value.strip() or "/health"
        return path if path.startswith("/") else f"/{path}"


class ServiceCreate(ServiceBase):
    slug: str | None = Field(default=None, max_length=80)


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    environment: ServiceEnvironment | None = None
    endpoint: str | None = Field(default=None, max_length=500)
    health_check_path: str | None = Field(default=None, max_length=200)
    owner_email: str | None = Field(default=None, max_length=255)
    team: str | None = Field(default=None, max_length=120)
    health_check_enabled: bool | None = None
    check_interval_seconds: int | None = Field(default=None, ge=15, le=3600)
    tags: list[str] | None = Field(default=None, max_length=20)
    status: ServiceStatus | None = Field(
        default=None, description="Manual override, e.g. after a maintenance window."
    )


class ServiceRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    status: str
    environment: str

    @classmethod
    def of(cls, service: Service | None) -> ServiceRef | None:
        if service is None:
            return None
        return cls(
            id=service.id,
            name=service.name,
            slug=service.slug,
            status=service.status,
            environment=service.environment,
        )


class ServiceResponse(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    description: str
    environment: str
    endpoint: str | None
    health_check_path: str
    owner_email: str | None
    team: str | None
    status: str
    last_health_check_at: datetime | None
    response_time_ms: float | None
    error_rate: float | None
    uptime_percentage: float | None
    health_check_enabled: bool
    check_interval_seconds: int
    is_simulated: bool
    tags: list[str]
    open_incident_count: int = 0
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, service: Service, open_incident_count: int = 0) -> ServiceResponse:
        return cls(
            id=service.id,
            name=service.name,
            slug=service.slug,
            description=service.description,
            environment=service.environment,
            endpoint=service.endpoint,
            health_check_path=service.health_check_path,
            owner_email=service.owner_email,
            team=service.team,
            status=service.status,
            last_health_check_at=service.last_health_check_at,
            response_time_ms=service.response_time_ms,
            error_rate=service.error_rate,
            uptime_percentage=service.uptime_percentage,
            health_check_enabled=service.health_check_enabled,
            check_interval_seconds=service.check_interval_seconds,
            is_simulated=service.is_simulated,
            tags=list(service.tags or []),
            open_incident_count=open_incident_count,
            created_at=service.created_at,
            updated_at=service.updated_at,
        )


class HealthCheckResult(BaseModel):
    service_id: uuid.UUID
    service_name: str
    status: str
    checked_at: datetime
    latency_ms: float | None = None
    simulated: bool
    message: str


class DependencyCreate(BaseModel):
    upstream_service_id: uuid.UUID = Field(description="The service that depends on another")
    downstream_service_id: uuid.UUID = Field(description="The dependency being called")
    dependency_type: str = Field(default="sync", max_length=40)
    is_critical: bool = True
    description: str = Field(default="", max_length=255)

    @field_validator("dependency_type")
    @classmethod
    def _allowed_type(cls, value: str) -> str:
        allowed = {"sync", "async", "database", "cache", "queue", "external"}
        normalised = value.strip().lower()
        if normalised not in allowed:
            raise ValueError(f"Dependency type must be one of: {', '.join(sorted(allowed))}")
        return normalised


class DependencyResponse(BaseModel):
    id: uuid.UUID
    upstream: ServiceRef
    downstream: ServiceRef
    dependency_type: str
    is_critical: bool
    description: str

    @classmethod
    def of(cls, dependency: ServiceDependency) -> DependencyResponse:
        return cls(
            id=dependency.id,
            upstream=ServiceRef.of(dependency.upstream_service),
            downstream=ServiceRef.of(dependency.downstream_service),
            dependency_type=dependency.dependency_type,
            is_critical=dependency.is_critical,
            description=dependency.description,
        )


class GraphNode(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    status: str
    environment: str
    team: str | None
    open_incident_count: int
    response_time_ms: float | None
    error_rate: float | None


class GraphEdge(BaseModel):
    id: uuid.UUID
    source: uuid.UUID = Field(description="Upstream (depends on) service id")
    target: uuid.UUID = Field(description="Downstream dependency id")
    dependency_type: str
    is_critical: bool


class ServiceGraphResponse(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    cycles: list[list[uuid.UUID]]
    generated_at: datetime


class ImpactAnalysis(BaseModel):
    service: ServiceRef
    dependents: list[ServiceRef]
    dependencies: list[ServiceRef]
    dependent_hops: dict[str, int]
    dependency_hops: dict[str, int]
    affected_incident_count: int
