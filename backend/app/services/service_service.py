"""Service registry logic: CRUD, dependency validation, health checks and graph."""

from __future__ import annotations

import hashlib
import uuid

import httpx
from fastapi import Request
from sqlalchemy.orm import Session

from app.algorithms.graph import Edge, ServiceGraph
from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.ssrf import validate_outbound_url
from app.core.timeutils import utcnow
from app.db.models.enums import ServiceStatus
from app.db.models.identity import User
from app.db.models.service import Service, ServiceDependency
from app.repositories.services import DependencyRepository, ServiceRepository
from app.schemas.common import Page
from app.schemas.service import (
    DependencyCreate,
    DependencyResponse,
    GraphEdge,
    GraphNode,
    HealthCheckResult,
    ImpactAnalysis,
    ServiceCreate,
    ServiceGraphResponse,
    ServiceRef,
    ServiceResponse,
    ServiceUpdate,
    slugify,
)
from app.services.audit_service import record_audit


class ServiceService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.services = ServiceRepository(db)
        self.dependencies = DependencyRepository(db)

    # ------------------------------------------------------------------ reads
    def list_services(
        self,
        actor: User,
        *,
        query: str | None = None,
        status: str | None = None,
        environment: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Page[ServiceResponse]:
        result = self.services.search(
            organization_id=actor.organization_id,
            query=query,
            status=status,
            environment=environment,
            page=page,
            page_size=page_size,
        )
        counts = self.services.open_incident_counts(actor.organization_id)
        items = [ServiceResponse.of(service, counts.get(service.id, 0)) for service in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_service(self, actor: User, service_id: uuid.UUID) -> ServiceResponse:
        service = self._get_or_404(actor, service_id)
        counts = self.services.open_incident_counts(actor.organization_id)
        return ServiceResponse.of(service, counts.get(service.id, 0))

    def list_dependencies(self, actor: User) -> list[DependencyResponse]:
        return [
            DependencyResponse.of(dependency)
            for dependency in self.dependencies.list_for_org(actor.organization_id)
        ]

    # ----------------------------------------------------------------- writes
    def create_service(
        self, actor: User, payload: ServiceCreate, request: Request | None = None
    ) -> ServiceResponse:
        if actor.role_names.isdisjoint({"admin", "engineer"}):
            raise UnprocessableError("Only administrators and engineers can add services.")

        slug = slugify(payload.slug or payload.name)
        if self.services.get_by_slug(actor.organization_id, slug) is not None:
            raise ConflictError(f"A service with the slug '{slug}' already exists.")

        endpoint = payload.endpoint
        if endpoint:
            endpoint = validate_outbound_url(endpoint, settings.health_check_allowlist)

        service = Service(
            organization_id=actor.organization_id,
            name=payload.name.strip(),
            slug=slug,
            description=payload.description,
            environment=str(payload.environment),
            endpoint=endpoint,
            health_check_path=payload.health_check_path,
            owner_email=payload.owner_email,
            team=payload.team,
            status=ServiceStatus.UNKNOWN,
            health_check_enabled=payload.health_check_enabled,
            check_interval_seconds=payload.check_interval_seconds,
            tags=payload.tags,
            # Without a real endpoint the service can only be simulated.
            is_simulated=endpoint is None,
        )
        self.services.add(service)
        record_audit(
            self.db,
            action="service.created",
            entity_type="service",
            entity_id=service.id,
            description=f"Service '{service.name}' registered",
            actor=actor,
            request=request,
        )
        self.db.commit()
        return ServiceResponse.of(service, 0)

    def update_service(
        self, actor: User, service_id: uuid.UUID, payload: ServiceUpdate, request: Request | None = None
    ) -> ServiceResponse:
        service = self._get_or_404(actor, service_id)
        updates = payload.model_dump(exclude_unset=True)

        if "endpoint" in updates:
            endpoint = updates["endpoint"]
            if endpoint:
                updates["endpoint"] = validate_outbound_url(endpoint, settings.health_check_allowlist)
                service.is_simulated = False
            else:
                service.is_simulated = True

        for field, value in updates.items():
            if field == "status" and value is not None:
                value = str(value)
            setattr(service, field, value)

        record_audit(
            self.db,
            action="service.updated",
            entity_type="service",
            entity_id=service.id,
            description=f"Service '{service.name}' updated",
            actor=actor,
            request=request,
            data={"fields": sorted(updates)},
        )
        self.db.commit()
        counts = self.services.open_incident_counts(actor.organization_id)
        return ServiceResponse.of(service, counts.get(service.id, 0))

    def delete_service(
        self, actor: User, service_id: uuid.UUID, request: Request | None = None
    ) -> None:
        service = self._get_or_404(actor, service_id)
        if actor.role_names.isdisjoint({"admin"}):
            raise UnprocessableError("Only administrators can remove services.")
        name = service.name
        self.services.delete(service)
        record_audit(
            self.db,
            action="service.deleted",
            entity_type="service",
            entity_id=service_id,
            description=f"Service '{name}' removed",
            actor=actor,
            request=request,
        )
        self.db.commit()

    # ------------------------------------------------------------ dependencies
    def create_dependency(
        self, actor: User, payload: DependencyCreate, request: Request | None = None
    ) -> DependencyResponse:
        upstream = self._get_or_404(actor, payload.upstream_service_id)
        downstream = self._get_or_404(actor, payload.downstream_service_id)

        if upstream.id == downstream.id:
            raise UnprocessableError("A service cannot depend on itself.")
        if self.dependencies.find_edge(upstream.id, downstream.id) is not None:
            raise ConflictError("This dependency already exists.")

        graph = self._graph(actor.organization_id)
        if graph.shortest_path(downstream.id, upstream.id) is not None:
            raise ConflictError(
                "This dependency would create a cycle in the service graph."
            )

        dependency = ServiceDependency(
            upstream_service_id=upstream.id,
            downstream_service_id=downstream.id,
            dependency_type=payload.dependency_type,
            is_critical=payload.is_critical,
            description=payload.description,
        )
        self.dependencies.add(dependency)
        record_audit(
            self.db,
            action="service.dependency_created",
            entity_type="service_dependency",
            entity_id=dependency.id,
            description=f"{upstream.name} now depends on {downstream.name}",
            actor=actor,
            request=request,
        )
        self.db.commit()
        self.db.refresh(dependency)
        return DependencyResponse.of(dependency)

    def delete_dependency(
        self, actor: User, dependency_id: uuid.UUID, request: Request | None = None
    ) -> None:
        dependency = self.dependencies.get_or_404(dependency_id, "Dependency not found.")
        if dependency.upstream_service.organization_id != actor.organization_id:
            raise NotFoundError("Dependency not found.")
        self.dependencies.delete(dependency)
        record_audit(
            self.db,
            action="service.dependency_deleted",
            entity_type="service_dependency",
            entity_id=dependency_id,
            description="Service dependency removed",
            actor=actor,
            request=request,
        )
        self.db.commit()

    # -------------------------------------------------------------- health
    def check_health(
        self, actor: User, service_id: uuid.UUID, request: Request | None = None
    ) -> HealthCheckResult:
        service = self._get_or_404(actor, service_id)

        if service.is_simulated or not service.endpoint:
            result = self._simulated_check(service)
        else:
            result = self._real_check(service)

        service.status = result.status
        service.last_health_check_at = result.checked_at
        service.response_time_ms = result.latency_ms
        record_audit(
            self.db,
            action="service.health_checked",
            entity_type="service",
            entity_id=service.id,
            description=f"Health check: {result.status}",
            actor=actor,
            request=request,
            data={"simulated": result.simulated, "latency_ms": result.latency_ms},
        )
        self.db.commit()
        return result

    def _simulated_check(self, service: Service) -> HealthCheckResult:
        """Deterministic pseudo-check for demo services (labelled as simulated).

        The registered status is honoured; latency jitters per minute using a
        hash so the UI shows movement without ever pretending to be telemetry.
        """
        now = utcnow()
        bucket = int(now.timestamp() // 60)
        digest = int(
            hashlib.sha256(f"{service.id}:{bucket}".encode()).hexdigest()[:8], 16
        )
        status = service.status
        if status not in {ServiceStatus.OPERATIONAL, ServiceStatus.DEGRADED, ServiceStatus.DOWN}:
            status = ServiceStatus.OPERATIONAL
        base_latency = 35 if status == ServiceStatus.OPERATIONAL else 420
        latency = float(base_latency + digest % 120)
        return HealthCheckResult(
            service_id=service.id,
            service_name=service.name,
            status=str(status),
            checked_at=now,
            latency_ms=round(latency, 1),
            simulated=True,
            message="Simulated health check (demo environment, not real telemetry).",
        )

    def _real_check(self, service: Service) -> HealthCheckResult:
        assert service.endpoint  # guarded by caller
        url = validate_outbound_url(service.endpoint, settings.health_check_allowlist)
        if service.health_check_path and not url.rstrip("/").endswith(service.health_check_path):
            url = f"{url.rstrip('/')}/{service.health_check_path.lstrip('/')}"

        started = utcnow()
        try:
            with httpx.Client(
                timeout=settings.health_check_timeout_seconds,
                follow_redirects=False,
                headers={"User-Agent": "AgentOps-HealthCheck/1.0"},
            ) as client:
                response = client.get(url)
            latency = (utcnow() - started).total_seconds() * 1000
            if response.status_code < 400:
                status = ServiceStatus.OPERATIONAL
            elif response.status_code < 500:
                status = ServiceStatus.DEGRADED
            else:
                status = ServiceStatus.DOWN
            return HealthCheckResult(
                service_id=service.id,
                service_name=service.name,
                status=str(status),
                checked_at=utcnow(),
                latency_ms=round(latency, 1),
                simulated=False,
                message=f"HTTP {response.status_code} in {latency:.0f} ms",
            )
        except httpx.TimeoutException:
            return HealthCheckResult(
                service_id=service.id,
                service_name=service.name,
                status=str(ServiceStatus.DOWN),
                checked_at=utcnow(),
                latency_ms=None,
                simulated=False,
                message=f"Timed out after {settings.health_check_timeout_seconds}s",
            )
        except httpx.HTTPError as exc:
            return HealthCheckResult(
                service_id=service.id,
                service_name=service.name,
                status=str(ServiceStatus.DOWN),
                checked_at=utcnow(),
                latency_ms=None,
                simulated=False,
                message=f"Request failed: {exc.__class__.__name__}",
            )

    # ------------------------------------------------------------------ graph
    def get_graph(self, actor: User) -> ServiceGraphResponse:
        services = self.services.list_for_org(actor.organization_id)
        edges = self.dependencies.list_for_org(actor.organization_id)
        counts = self.services.open_incident_counts(actor.organization_id)
        graph = self._graph(actor.organization_id, services=services, edges=edges)

        nodes = [
            GraphNode(
                id=service.id,
                name=service.name,
                slug=service.slug,
                status=service.status,
                environment=service.environment,
                team=service.team,
                open_incident_count=counts.get(service.id, 0),
                response_time_ms=service.response_time_ms,
                error_rate=service.error_rate,
            )
            for service in services
        ]
        graph_edges = [
            GraphEdge(
                id=edge.id,
                source=edge.upstream_service_id,
                target=edge.downstream_service_id,
                dependency_type=edge.dependency_type,
                is_critical=edge.is_critical,
            )
            for edge in edges
        ]
        return ServiceGraphResponse(
            nodes=nodes,
            edges=graph_edges,
            cycles=graph.detect_cycles(),
            generated_at=utcnow(),
        )

    def impact_analysis(self, actor: User, service_id: uuid.UUID) -> ImpactAnalysis:
        service = self._get_or_404(actor, service_id)
        services = {item.id: item for item in self.services.list_for_org(actor.organization_id)}
        edges = self.dependencies.list_for_org(actor.organization_id)
        graph = self._graph(actor.organization_id, services=list(services.values()), edges=edges)

        dependents = graph.reachable_dependents(service.id)
        dependencies = graph.reachable_dependencies(service.id)

        affected_ids = [service.id, *dependents.nodes]
        from app.db.models.enums import ACTIVE_INCIDENT_STATUSES
        from app.db.models.incident import Incident

        active = (
            self.db.query(Incident)
            .filter(
                Incident.organization_id == actor.organization_id,
                Incident.service_id.in_(affected_ids),
                Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
            )
            .count()
        )

        return ImpactAnalysis(
            service=ServiceRef.of(service),
            dependents=[ServiceRef.of(services[i]) for i in dependents.nodes if i in services],
            dependencies=[ServiceRef.of(services[i]) for i in dependencies.nodes if i in services],
            dependent_hops={str(node): hops for node, hops in dependents.distances.items()},
            dependency_hops={str(node): hops for node, hops in dependencies.distances.items()},
            affected_incident_count=int(active),
        )

    # ---------------------------------------------------------------- private
    def _get_or_404(self, actor: User, service_id: uuid.UUID) -> Service:
        service = self.services.get_for_org(actor.organization_id, service_id)
        if service is None:
            raise NotFoundError("Service not found.")
        return service

    def _graph(
        self,
        organization_id: uuid.UUID,
        *,
        services: list[Service] | None = None,
        edges: list[ServiceDependency] | None = None,
    ) -> ServiceGraph:
        services = services if services is not None else self.services.list_for_org(organization_id)
        edges = edges if edges is not None else self.dependencies.list_for_org(organization_id)
        allowed = {service.id for service in services}
        graph_edges = [
            Edge(
                upstream=edge.upstream_service_id,
                downstream=edge.downstream_service_id,
                label=edge.dependency_type,
                is_critical=edge.is_critical,
            )
            for edge in edges
            if edge.upstream_service_id in allowed and edge.downstream_service_id in allowed
        ]
        return ServiceGraph(graph_edges)
