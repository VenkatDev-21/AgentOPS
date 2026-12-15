"""Bounded, read-only tools available to agents.

Agents never touch the ORM directly and never run free-form queries. Every tool
here has a fixed name, fixed arguments, hard row limits and returns a compact
dictionary that is safe to place inside a prompt. This is the boundary that
keeps prompt injection from turning into data exfiltration.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.algorithms.graph import Edge, ServiceGraph
from app.core.timeutils import ensure_utc, iso, utcnow
from app.db.models.identity import User
from app.db.models.incident import Incident
from app.db.models.log import LogEvent
from app.repositories.analysis import AnalysisRepository, LogCluster
from app.services.knowledge_service import KnowledgeService


@dataclass(slots=True)
class ToolResult:
    name: str
    summary: str
    data: Any


class _OrgActor:
    """Minimal actor shim for read-only service calls."""

    def __init__(self, organization_id: uuid.UUID) -> None:
        self.organization_id = organization_id


class Toolbox:
    def __init__(self, db: Session, *, incident: Incident, actor: User | None) -> None:
        self.db = db
        self.incident = incident
        self.actor = actor
        self.repo = AnalysisRepository(db)
        self._services: dict[uuid.UUID, Any] | None = None
        self._graph: ServiceGraph | None = None

    # ------------------------------------------------------------- lifecycle
    @property
    def detected_at(self):
        return ensure_utc(self.incident.detected_at) or utcnow()

    def window(self, *, before_minutes: int = 60, after_minutes: int = 240):
        start = self.detected_at - timedelta(minutes=before_minutes)
        end = self.detected_at + timedelta(minutes=after_minutes)
        return start, end

    # ----------------------------------------------------------------- tools
    def incident_context(self) -> ToolResult:
        incident = self.incident
        service = getattr(incident, "service", None)
        data = {
            "reference": incident.reference,
            "title": incident.title,
            "description": incident.description[:1200],
            "severity": incident.severity,
            "status": incident.status,
            "source": incident.source,
            "detected_at": iso(incident.detected_at),
            "service": (
                {
                    "id": str(service.id),
                    "name": service.name,
                    "slug": service.slug,
                    "environment": service.environment,
                    "status": service.status,
                }
                if service is not None
                else None
            ),
            "impact_summary": incident.impact_summary[:800],
            "tags": list(incident.tags or []),
        }
        return ToolResult(
            name="incident_context",
            summary=f"{incident.reference} {incident.severity}/{incident.status}",
            data=data,
        )

    def log_clusters(self, *, limit: int = 8) -> ToolResult:
        start, end = self.window()
        clusters = self.repo.log_clusters(
            self.incident.organization_id,
            since=start,
            until=end,
            service_name=self._incident_service_name(),
            incident_id=self.incident.id,
            limit=min(max(limit, 1), 20),
            sample=1_500,
        )
        return ToolResult(
            name="log_clusters",
            summary=f"{len(clusters)} repeated error patterns in window",
            data=[self._cluster_payload(cluster) for cluster in clusters],
        )

    def error_logs(self, *, limit: int = 40) -> ToolResult:
        start, end = self.window()
        events = self.repo.log_events(
            self.incident.organization_id,
            since=start,
            until=end,
            service_name=self._incident_service_name(),
            levels=["ERROR", "CRITICAL"],
            incident_id=self.incident.id,
            limit=min(max(limit, 1), 70),
        )
        return ToolResult(
            name="error_logs",
            summary=f"{len(events)} error/critical log lines in window",
            data=[self._event_payload(event) for event in events],
        )

    def alerts(self, *, limit: int = 8) -> ToolResult:
        service = getattr(self.incident, "service", None)
        alerts = self.repo.alerts(
            self.incident.organization_id,
            service_id=service.id if service is not None else None,
            limit=min(max(limit, 1), 20),
        )
        data = [
            {
                "id": str(alert.id),
                "name": alert.name,
                "severity": alert.severity,
                "status": alert.status,
                "source": alert.source,
                "triggered_at": iso(alert.triggered_at),
                "description": alert.description[:400],
            }
            for alert in alerts
        ]
        return ToolResult(name="alerts", summary=f"{len(alerts)} related alerts", data=data)

    def dependency_context(self) -> ToolResult:
        service = getattr(self.incident, "service", None)
        if service is None:
            return ToolResult(
                name="dependency_context",
                summary="no service attached to this incident",
                data={"upstream": [], "downstream": [], "blast_radius": [], "cycles": []},
            )
        services = self._service_map()
        graph = self._service_graph()
        downstream = [
            {
                "name": (
                    services[edge.downstream].name
                    if edge.downstream in services
                    else str(edge.downstream)
                ),
                "critical": edge.is_critical,
                "type": edge.label,
            }
            for edge in graph.dependencies(service.id)
        ]
        upstream = [
            {
                "name": services[edge.upstream].name if edge.upstream in services else str(edge.upstream),
                "critical": edge.is_critical,
                "type": edge.label,
            }
            for edge in graph.dependents(service.id)
        ]
        radius = graph.reachable_dependents(service.id)
        blast = [
            {"name": services[node].name if node in services else str(node), "hops": hops}
            for node, hops in sorted(radius.distances.items(), key=lambda item: item[1])
        ][:10]
        cycles = [
            [services[node].name if node in services else str(node) for node in cycle]
            for cycle in graph.detect_cycles()
        ][:3]
        return ToolResult(
            name="dependency_context",
            summary=(
                f"{len(downstream)} downstream, {len(upstream)} upstream, "
                f"{len(blast)} in blast radius"
            ),
            data={
                "service": service.name,
                "downstream": downstream,
                "upstream": upstream,
                "blast_radius": blast,
                "cycles": cycles,
            },
        )

    def service_health(self) -> ToolResult:
        service = getattr(self.incident, "service", None)
        if service is None:
            return ToolResult(name="service_health", summary="no service attached", data=[])
        services = self._service_map()
        graph = self._service_graph()
        neighbours = {service.id}
        neighbours.update(edge.downstream for edge in graph.dependencies(service.id))
        neighbours.update(edge.upstream for edge in graph.dependents(service.id))
        data = []
        for service_id in list(neighbours)[:12]:
            item = services.get(service_id)
            if item is None:
                continue
            data.append(
                {
                    "name": item.name,
                    "status": item.status,
                    "is_simulated": item.is_simulated,
                    "response_time_ms": item.response_time_ms,
                    "error_rate": item.error_rate,
                    "uptime_percentage": item.uptime_percentage,
                    "last_health_check_at": iso(item.last_health_check_at),
                    "active_incidents": self.repo.active_incidents_for_service(
                        self.incident.organization_id, item.id
                    ),
                }
            )
        return ToolResult(name="service_health", summary=f"{len(data)} services inspected", data=data)

    def runbooks(self, *, query: str, top_k: int = 4) -> ToolResult:
        actor = self.actor or _OrgActor(self.incident.organization_id)
        response = KnowledgeService(self.db).search(
            actor, query=query[:200], top_k=min(max(top_k, 1), 6)
        )
        data = [
            {
                "chunk_id": str(hit.chunk_id),
                "document_id": str(hit.document_id),
                "document_title": hit.document_title,
                "section_title": hit.section_title,
                "score": hit.score,
                "content": hit.content[:900],
            }
            for hit in response.hits
        ]
        return ToolResult(name="runbooks", summary=f"{len(data)} runbook passages", data=data)

    def similar_incidents(self, *, limit: int = 4) -> ToolResult:
        service = getattr(self.incident, "service", None)
        incidents = self.repo.similar_incidents(
            self.incident.organization_id,
            exclude_id=self.incident.id,
            service_id=service.id if service is not None else None,
            limit=min(max(limit, 1), 8),
        )
        data = [
            {
                "reference": item.reference,
                "title": item.title,
                "severity": item.severity,
                "root_cause_summary": (item.root_cause_summary or "")[:600],
                "resolved_at": iso(item.resolved_at),
            }
            for item in incidents
        ]
        return ToolResult(name="similar_incidents", summary=f"{len(data)} prior incidents", data=data)

    def call(self, name: str, **kwargs: Any) -> ToolResult:
        """Allow-listed dispatch. Unknown tools raise, never execute."""
        tools = {
            "incident_context": lambda: self.incident_context(),
            "log_clusters": lambda: self.log_clusters(**kwargs),
            "error_logs": lambda: self.error_logs(**kwargs),
            "alerts": lambda: self.alerts(**kwargs),
            "dependency_context": lambda: self.dependency_context(),
            "service_health": lambda: self.service_health(),
            "runbooks": lambda: self.runbooks(**kwargs),
            "similar_incidents": lambda: self.similar_incidents(**kwargs),
        }
        handler = tools.get(name)
        if handler is None:
            raise ValueError(f"Unknown tool: {name}")
        return handler()

    # --------------------------------------------------------------- helpers
    def _incident_service_name(self) -> str | None:
        service = getattr(self.incident, "service", None)
        return service.name if service is not None else None

    def _service_map(self) -> dict[uuid.UUID, Any]:
        if self._services is None:
            self._services = {
                service.id: service
                for service in self.repo.services(self.incident.organization_id)
            }
        return self._services

    def _service_graph(self) -> ServiceGraph:
        if self._graph is None:
            allowed = set(self._service_map())
            edges = [
                Edge(
                    upstream=edge.upstream_service_id,
                    downstream=edge.downstream_service_id,
                    label=edge.dependency_type,
                    is_critical=edge.is_critical,
                )
                for edge in self.repo.dependencies(self.incident.organization_id)
                if edge.upstream_service_id in allowed and edge.downstream_service_id in allowed
            ]
            self._graph = ServiceGraph(edges)
        return self._graph

    @staticmethod
    def _cluster_payload(cluster: LogCluster) -> dict[str, Any]:
        return {
            "fingerprint": cluster.fingerprint[:16],
            "level": cluster.level,
            "count": cluster.count,
            "service": cluster.service_name,
            "first_seen": iso(cluster.first_seen),
            "last_seen": iso(cluster.last_seen),
            "message": cluster.message[:400],
            "event_ids": [str(event_id) for event_id in cluster.event_ids],
        }

    @staticmethod
    def _event_payload(event: LogEvent) -> dict[str, Any]:
        return {
            "id": str(event.id),
            "timestamp": iso(event.timestamp),
            "level": event.level,
            "service": event.service_name,
            "hostname": event.hostname,
            "message": event.message[:400],
            "fingerprint": event.fingerprint[:16],
            "correlation_id": event.correlation_id,
        }
