"""Incident, timeline and alert queries."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db.models.enums import ACTIVE_INCIDENT_STATUSES, SEVERITY_WEIGHT, AlertStatus
from app.db.models.incident import Alert, Incident, IncidentEvent
from app.repositories.base import BaseRepository

# Sort most severe first, then oldest unresolved first (FIFO within severity).
_SEVERITY_ORDER = case(
    *[(Incident.severity == key, weight) for key, weight in SEVERITY_WEIGHT.items()],
    else_=6,
)


class IncidentRepository(BaseRepository[Incident]):
    model = Incident

    def __init__(self, db: Session) -> None:
        super().__init__(db)

    def get_for_org(self, organization_id: uuid.UUID, incident_id: uuid.UUID) -> Incident | None:
        stmt = (
            select(Incident)
            .where(Incident.organization_id == organization_id, Incident.id == incident_id)
            .options(
                selectinload(Incident.service),
                selectinload(Incident.alerts),
                selectinload(Incident.events),
            )
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        status: list[str] | None = None,
        severity: list[str] | None = None,
        service_id: uuid.UUID | None = None,
        assigned_to_id: uuid.UUID | None = None,
        active_only: bool = False,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        sort: str = "priority",
        page: int = 1,
        page_size: int = 20,
    ):
        stmt = select(Incident).where(Incident.organization_id == organization_id).options(
            selectinload(Incident.service)
        )
        if query:
            like = f"%{query.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Incident.title).like(like),
                    func.lower(Incident.reference).like(like),
                    func.lower(Incident.description).like(like),
                )
            )
        if status:
            stmt = stmt.where(Incident.status.in_(status))
        if active_only:
            stmt = stmt.where(Incident.status.in_(ACTIVE_INCIDENT_STATUSES))
        if severity:
            stmt = stmt.where(Incident.severity.in_(severity))
        if service_id:
            stmt = stmt.where(Incident.service_id == service_id)
        if assigned_to_id:
            stmt = stmt.where(Incident.assigned_to_id == assigned_to_id)
        if created_from:
            stmt = stmt.where(Incident.detected_at >= created_from)
        if created_to:
            stmt = stmt.where(Incident.detected_at <= created_to)

        if sort == "newest":
            stmt = stmt.order_by(Incident.detected_at.desc())
        elif sort == "oldest":
            stmt = stmt.order_by(Incident.detected_at.asc())
        elif sort == "severity":
            stmt = stmt.order_by(_SEVERITY_ORDER.asc(), Incident.detected_at.desc())
        else:  # priority: severity then oldest first
            stmt = stmt.order_by(_SEVERITY_ORDER.asc(), Incident.detected_at.asc())

        return self.paginate(stmt, page, page_size)

    def next_reference(self, year: int) -> str:
        """INC-YYYY-NNNN, derived from the highest existing suffix for that year."""
        prefix = f"INC-{year}-"
        stmt = select(Incident.reference).where(Incident.reference.like(f"{prefix}%"))
        existing = [row[0] for row in self.db.execute(stmt).all()]
        highest = 0
        for reference in existing:
            try:
                highest = max(highest, int(reference.rsplit("-", 1)[1]))
            except (IndexError, ValueError):
                continue
        return f"{prefix}{highest + 1:04d}"

    def add_timeline_event(
        self,
        incident: Incident,
        *,
        event_type: str,
        message: str,
        actor_type: str = "system",
        actor_id: uuid.UUID | None = None,
        data: dict | None = None,
    ) -> IncidentEvent:
        event = IncidentEvent(
            incident_id=incident.id,
            event_type=event_type,
            message=message,
            actor_type=actor_type,
            actor_id=actor_id,
            data=data or {},
        )
        # Append through the relationship (not just Session.add) so an already
        # loaded ``incident.events`` collection stays consistent for the
        # response built immediately after this call.
        incident.events.append(event)
        self.db.flush()
        return event

    def count_by_status(self, organization_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(Incident.status, func.count(Incident.id))
            .where(Incident.organization_id == organization_id)
            .group_by(Incident.status)
        )
        return {status: int(count) for status, count in self.db.execute(stmt).all()}

    def count_by_severity(self, organization_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(Incident.severity, func.count(Incident.id))
            .where(Incident.organization_id == organization_id)
            .group_by(Incident.severity)
        )
        return {sev: int(count) for sev, count in self.db.execute(stmt).all()}

    def latest_ids(self, incident_id: uuid.UUID) -> dict[str, uuid.UUID | None]:
        """Cheap lookups for the detail page without loading full relations."""
        from app.db.models.agent import AgentRun
        from app.db.models.remediation import RemediationPlan
        from app.db.models.report import IncidentReport

        run = self.db.execute(
            select(AgentRun.id)
            .where(AgentRun.incident_id == incident_id)
            .order_by(AgentRun.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        report = self.db.execute(
            select(IncidentReport.id)
            .where(IncidentReport.incident_id == incident_id)
            .order_by(IncidentReport.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        plan = self.db.execute(
            select(RemediationPlan.id)
            .where(RemediationPlan.incident_id == incident_id)
            .order_by(RemediationPlan.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        return {"agent_run_id": run, "report_id": report, "plan_id": plan}


class AlertRepository(BaseRepository[Alert]):
    model = Alert

    def __init__(self, db: Session) -> None:
        super().__init__(db)

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        incident_id: uuid.UUID | None = None,
        service_id: uuid.UUID | None = None,
        status: list[str] | None = None,
        severity: list[str] | None = None,
        page: int = 1,
        page_size: int = 50,
    ):
        stmt = select(Alert).where(Alert.organization_id == organization_id)
        if incident_id:
            stmt = stmt.where(Alert.incident_id == incident_id)
        if service_id:
            stmt = stmt.where(Alert.service_id == service_id)
        if status:
            stmt = stmt.where(Alert.status.in_(status))
        if severity:
            stmt = stmt.where(Alert.severity.in_(severity))
        stmt = stmt.order_by(Alert.triggered_at.desc())
        return self.paginate(stmt, page, page_size)

    def find_open_by_fingerprint(
        self, organization_id: uuid.UUID, fingerprint: str
    ) -> Alert | None:
        """Deduplication: an open alert with the same fingerprint is reused."""
        stmt = select(Alert).where(
            Alert.organization_id == organization_id,
            Alert.fingerprint == fingerprint,
            Alert.status == AlertStatus.OPEN,
        )
        return self.db.execute(stmt).scalars().first()
