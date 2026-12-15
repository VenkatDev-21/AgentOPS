"""Incident, alert and timeline schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.core.timeutils import ensure_utc
from app.db.models.enums import AlertStatus, IncidentStatus, Severity
from app.db.models.incident import Alert, Incident, IncidentEvent
from app.schemas.service import ServiceRef


class UserRef(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str

    @classmethod
    def of(cls, user) -> UserRef | None:  # noqa: ANN001 - ORM user
        if user is None:
            return None
        return cls(id=user.id, full_name=user.full_name, email=user.email)


class IncidentCreate(BaseModel):
    title: str = Field(min_length=5, max_length=255)
    description: str = Field(default="", max_length=5000)
    severity: Severity = Severity.MEDIUM
    service_id: uuid.UUID | None = None
    assigned_to_id: uuid.UUID | None = None
    impact_summary: str = Field(default="", max_length=2000)
    detected_at: datetime | None = None
    source: str = Field(default="manual", max_length=40)
    tags: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("title")
    @classmethod
    def _tidy_title(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("detected_at")
    @classmethod
    def _not_in_future(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        aware = ensure_utc(value)
        from app.core.timeutils import utcnow

        if aware and aware > utcnow():
            raise ValueError("detected_at cannot be in the future.")
        return aware


class IncidentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=5, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    severity: Severity | None = None
    status: IncidentStatus | None = None
    service_id: uuid.UUID | None = None
    assigned_to_id: uuid.UUID | None = None
    impact_summary: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = Field(default=None, max_length=20)


class ResolveIncidentRequest(BaseModel):
    resolution_note: str = Field(default="", max_length=2000)
    confirmed_root_cause: str | None = Field(default=None, max_length=2000)


class ReopenIncidentRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class AddNoteRequest(BaseModel):
    message: str = Field(min_length=2, max_length=2000)


class TimelineEntry(BaseModel):
    id: uuid.UUID
    event_type: str
    message: str
    actor_type: str
    actor: UserRef | None = None
    data: dict
    created_at: datetime

    @classmethod
    def of(cls, event: IncidentEvent, actor: UserRef | None = None) -> TimelineEntry:
        return cls(
            id=event.id,
            event_type=event.event_type,
            message=event.message,
            actor_type=event.actor_type,
            actor=actor,
            data=event.data or {},
            created_at=event.created_at,
        )


class IncidentListItem(BaseModel):
    id: uuid.UUID
    reference: str
    title: str
    severity: str
    status: str
    source: str
    service: ServiceRef | None
    assigned_to: UserRef | None
    detected_at: datetime
    resolved_at: datetime | None
    is_sample: bool
    tags: list[str]
    created_at: datetime

    @classmethod
    def of(cls, incident: Incident, assigned_to: UserRef | None = None) -> IncidentListItem:
        return cls(
            id=incident.id,
            reference=incident.reference,
            title=incident.title,
            severity=incident.severity,
            status=incident.status,
            source=incident.source,
            service=ServiceRef.of(incident.service),
            assigned_to=assigned_to,
            detected_at=incident.detected_at,
            resolved_at=incident.resolved_at,
            is_sample=incident.is_sample,
            tags=list(incident.tags or []),
            created_at=incident.created_at,
        )


class AlertResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    severity: str
    status: str
    source: str
    service: ServiceRef | None
    fingerprint: str
    triggered_at: datetime
    resolved_at: datetime | None
    labels: dict
    is_sample: bool

    @classmethod
    def of(cls, alert: Alert, service: ServiceRef | None = None) -> AlertResponse:
        return cls(
            id=alert.id,
            name=alert.name,
            description=alert.description,
            severity=alert.severity,
            status=alert.status,
            source=alert.source,
            service=service,
            fingerprint=alert.fingerprint,
            triggered_at=alert.triggered_at,
            resolved_at=alert.resolved_at,
            labels=alert.labels or {},
            is_sample=alert.is_sample,
        )


class AlertCreate(BaseModel):
    name: str = Field(min_length=3, max_length=255)
    description: str = Field(default="", max_length=2000)
    severity: Severity = Severity.MEDIUM
    source: str = Field(default="monitoring", max_length=80)
    service_id: uuid.UUID | None = None
    incident_id: uuid.UUID | None = None
    external_id: str | None = Field(default=None, max_length=120)
    triggered_at: datetime | None = None
    labels: dict = Field(default_factory=dict)


class AlertUpdate(BaseModel):
    status: AlertStatus | None = None
    incident_id: uuid.UUID | None = None


class IncidentDetail(BaseModel):
    id: uuid.UUID
    reference: str
    title: str
    description: str
    severity: str
    status: str
    source: str
    service: ServiceRef | None
    assigned_to: UserRef | None
    created_by: UserRef | None
    detected_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    impact_summary: str
    root_cause_summary: str | None
    root_cause_confidence: float | None
    tags: list[str]
    is_sample: bool
    created_at: datetime
    updated_at: datetime
    timeline: list[TimelineEntry]
    alerts: list[AlertResponse]
    latest_agent_run_id: uuid.UUID | None = None
    latest_report_id: uuid.UUID | None = None
    latest_plan_id: uuid.UUID | None = None

    @classmethod
    def of(
        cls,
        incident: Incident,
        *,
        timeline: list[TimelineEntry],
        alerts: list[AlertResponse],
        assigned_to: UserRef | None = None,
        created_by: UserRef | None = None,
        latest: dict[str, uuid.UUID | None] | None = None,
    ) -> IncidentDetail:
        latest = latest or {}
        service = ServiceRef.of(incident.service)
        return cls(
            id=incident.id,
            reference=incident.reference,
            title=incident.title,
            description=incident.description,
            severity=incident.severity,
            status=incident.status,
            source=incident.source,
            service=service,
            assigned_to=assigned_to,
            created_by=created_by,
            detected_at=incident.detected_at,
            acknowledged_at=incident.acknowledged_at,
            resolved_at=incident.resolved_at,
            closed_at=incident.closed_at,
            impact_summary=incident.impact_summary,
            root_cause_summary=incident.root_cause_summary,
            root_cause_confidence=incident.root_cause_confidence,
            tags=list(incident.tags or []),
            is_sample=incident.is_sample,
            created_at=incident.created_at,
            updated_at=incident.updated_at,
            timeline=timeline,
            alerts=[AlertResponse.of(alert, service) for alert in alerts],
            latest_agent_run_id=latest.get("agent_run_id"),
            latest_report_id=latest.get("report_id"),
            latest_plan_id=latest.get("plan_id"),
        )
