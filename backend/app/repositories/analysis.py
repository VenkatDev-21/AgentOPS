"""Read-only analysis queries used by the agents.

These are bounded queries: every method takes a hard ``limit`` so a pathological
window cannot pour thousands of rows into a prompt. Clustering happens over a
bounded sample, which is O(n log n) in the worst case and usually O(n).
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from app.db.models.enums import AlertStatus, LogLevel, Severity
from app.db.models.incident import Alert, Incident
from app.db.models.log import LogEvent
from app.db.models.service import Service, ServiceDependency


@dataclass(slots=True)
class LogCluster:
    fingerprint: str
    level: str
    message: str
    service_name: str | None
    count: int
    first_seen: datetime | None
    last_seen: datetime | None
    event_ids: list[uuid.UUID] = field(default_factory=list)


class AnalysisRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------ logs
    def _log_stmt(
        self,
        organization_id: uuid.UUID,
        *,
        since: datetime | None,
        until: datetime | None,
        service_name: str | None,
        levels: list[str] | None,
        incident_id: uuid.UUID | None = None,
    ) -> Select:
        stmt = select(LogEvent).where(LogEvent.organization_id == organization_id)

        window = [
            condition
            for condition in (
                LogEvent.timestamp >= since if since is not None else None,
                LogEvent.timestamp <= until if until is not None else None,
            )
            if condition is not None
        ]
        scope = []
        if incident_id is not None:
            # Evidence uploaded against the incident is always in scope: operators may
            # attach a file whose own timestamps fall outside the default lookback.
            scope.append(LogEvent.incident_id == incident_id)
        if service_name:
            scope.append(and_(LogEvent.service_name == service_name, *window))
        elif incident_id is None:
            scope.extend(window)
        if scope:
            stmt = stmt.where(or_(*scope))
        if levels:
            stmt = stmt.where(LogEvent.level.in_(levels))
        return stmt

    def log_events(
        self,
        organization_id: uuid.UUID,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        service_name: str | None = None,
        levels: list[str] | None = None,
        incident_id: uuid.UUID | None = None,
        limit: int = 60,
    ) -> list[LogEvent]:
        stmt = (
            self._log_stmt(
                organization_id,
                since=since,
                until=until,
                service_name=service_name,
                levels=levels,
                incident_id=incident_id,
            )
            .order_by(LogEvent.timestamp.desc())
            .limit(limit)
        )
        return list(self.db.execute(stmt).scalars())

    def log_clusters(
        self,
        organization_id: uuid.UUID,
        *,
        since: datetime,
        until: datetime | None = None,
        service_name: str | None = None,
        incident_id: uuid.UUID | None = None,
        limit: int = 8,
        sample: int = 2_000,
    ) -> list[LogCluster]:
        events = self.log_events(
            organization_id,
            since=since,
            until=until,
            service_name=service_name,
            levels=[str(LogLevel.ERROR), str(LogLevel.CRITICAL), str(LogLevel.WARNING)],
            incident_id=incident_id,
            limit=sample,
        )
        grouped: dict[str, LogCluster] = {}
        for event in events:
            cluster = grouped.get(event.fingerprint)
            if cluster is None:
                grouped[event.fingerprint] = LogCluster(
                    fingerprint=event.fingerprint,
                    level=event.level,
                    message=event.message,
                    service_name=event.service_name,
                    count=1,
                    first_seen=event.timestamp,
                    last_seen=event.timestamp,
                    event_ids=[event.id],
                )
                continue
            cluster.count += 1
            if event.timestamp and (cluster.first_seen is None or event.timestamp < cluster.first_seen):
                cluster.first_seen = event.timestamp
            if event.timestamp and (cluster.last_seen is None or event.timestamp > cluster.last_seen):
                cluster.last_seen = event.timestamp
            if len(cluster.event_ids) < 5:
                cluster.event_ids.append(event.id)
        return sorted(grouped.values(), key=lambda item: item.count, reverse=True)[:limit]

    def log_level_counts(
        self,
        organization_id: uuid.UUID,
        *,
        since: datetime,
        until: datetime | None = None,
        service_name: str | None = None,
    ) -> dict[str, int]:
        events = self.log_events(
            organization_id,
            since=since,
            until=until,
            service_name=service_name,
            limit=2_000,
        )
        counts = Counter(str(event.level) for event in events)
        return dict(counts)

    # --------------------------------------------------------------- context
    def alerts(
        self,
        organization_id: uuid.UUID,
        *,
        service_id: uuid.UUID | None = None,
        limit: int = 10,
    ) -> list[Alert]:
        stmt = select(Alert).where(Alert.organization_id == organization_id)
        if service_id is not None:
            stmt = stmt.where(Alert.service_id == service_id)
        stmt = stmt.order_by(Alert.triggered_at.desc()).limit(limit)
        return list(self.db.execute(stmt).scalars())

    def open_alert_count(self, organization_id: uuid.UUID) -> int:
        stmt = (
            select(Alert)
            .where(Alert.organization_id == organization_id, Alert.status == AlertStatus.OPEN)
            .limit(500)
        )
        return len(list(self.db.execute(stmt).scalars()))

    def similar_incidents(
        self,
        organization_id: uuid.UUID,
        *,
        exclude_id: uuid.UUID,
        service_id: uuid.UUID | None,
        since_days: int = 120,
        limit: int = 5,
    ) -> list[Incident]:
        since = datetime.now(UTC) - timedelta(days=since_days)
        stmt = (
            select(Incident)
            .where(
                Incident.organization_id == organization_id,
                Incident.id != exclude_id,
                Incident.created_at >= since,
                Incident.root_cause_summary.is_not(None),
            )
            .order_by(Incident.created_at.desc())
            .limit(50)
        )
        if service_id is not None:
            stmt = stmt.where(Incident.service_id == service_id)
        return list(self.db.execute(stmt).scalars())[:limit]

    # -------------------------------------------------------------- services
    def services(self, organization_id: uuid.UUID) -> list[Service]:
        stmt = (
            select(Service)
            .where(Service.organization_id == organization_id)
            .order_by(Service.name)
        )
        return list(self.db.execute(stmt).scalars())

    def dependencies(self, organization_id: uuid.UUID) -> list[ServiceDependency]:
        stmt = (
            select(ServiceDependency)
            .join(Service, Service.id == ServiceDependency.upstream_service_id)
            .where(Service.organization_id == organization_id)
        )
        return list(self.db.execute(stmt).scalars())

    def active_incidents_for_service(
        self, organization_id: uuid.UUID, service_id: uuid.UUID
    ) -> int:
        stmt = (
            select(Incident)
            .where(
                Incident.organization_id == organization_id,
                Incident.service_id == service_id,
                Incident.status.not_in([str(s) for s in ("resolved", "closed")]),
            )
            .limit(100)
        )
        return len(list(self.db.execute(stmt).scalars()))


__all__ = ["AnalysisRepository", "LogCluster", "Severity"]
