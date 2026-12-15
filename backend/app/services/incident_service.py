"""Incident lifecycle, timeline and alert ingestion.

Two rules keep this module honest:

1. **Status changes go through one state machine.** ``ALLOWED_TRANSITIONS`` is
   the single source of truth, so the API, the agents and any future importer
   cannot invent illegal jumps (e.g. open -> verifying).
2. **Every mutation writes a timeline entry and an audit record.** The timeline
   is the human story, the audit trail is the compliance evidence. Neither is
   ever rewritten; both are append-only.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    UnprocessableError,
)
from app.core.timeutils import ensure_utc, utcnow
from app.db.models.enums import AlertStatus, IncidentStatus, Severity
from app.db.models.identity import User
from app.db.models.incident import Alert, Incident
from app.repositories.incidents import AlertRepository, IncidentRepository
from app.repositories.services import ServiceRepository
from app.repositories.users import UserRepository
from app.schemas.common import Page
from app.schemas.incident import (
    AddNoteRequest,
    AlertCreate,
    AlertResponse,
    AlertUpdate,
    IncidentCreate,
    IncidentDetail,
    IncidentListItem,
    IncidentUpdate,
    ReopenIncidentRequest,
    ResolveIncidentRequest,
    TimelineEntry,
    UserRef,
)
from app.schemas.service import ServiceRef
from app.services.audit_service import record_audit

# Status -> statuses it may legally move to. Terminal states are revisitable by
# reopening, because real incidents do come back.
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    IncidentStatus.OPEN: {
        IncidentStatus.ACKNOWLEDGED,
        IncidentStatus.INVESTIGATING,
        IncidentStatus.RESOLVED,
        IncidentStatus.CLOSED,
        IncidentStatus.FAILED,
    },
    IncidentStatus.ACKNOWLEDGED: {
        IncidentStatus.OPEN,
        IncidentStatus.INVESTIGATING,
        IncidentStatus.RESOLVED,
        IncidentStatus.CLOSED,
        IncidentStatus.FAILED,
    },
    IncidentStatus.INVESTIGATING: {
        IncidentStatus.ACKNOWLEDGED,
        IncidentStatus.AWAITING_APPROVAL,
        IncidentStatus.REMEDIATING,
        IncidentStatus.RESOLVED,
        IncidentStatus.FAILED,
    },
    IncidentStatus.AWAITING_APPROVAL: {
        IncidentStatus.INVESTIGATING,
        IncidentStatus.REMEDIATING,
        IncidentStatus.RESOLVED,
        IncidentStatus.FAILED,
    },
    IncidentStatus.REMEDIATING: {
        IncidentStatus.INVESTIGATING,
        IncidentStatus.VERIFYING,
        IncidentStatus.RESOLVED,
        IncidentStatus.FAILED,
    },
    IncidentStatus.VERIFYING: {
        IncidentStatus.INVESTIGATING,
        IncidentStatus.REMEDIATING,
        IncidentStatus.RESOLVED,
        IncidentStatus.FAILED,
    },
    IncidentStatus.RESOLVED: {IncidentStatus.CLOSED, IncidentStatus.OPEN},
    IncidentStatus.CLOSED: {IncidentStatus.OPEN},
    IncidentStatus.FAILED: {
        IncidentStatus.OPEN,
        IncidentStatus.INVESTIGATING,
        IncidentStatus.RESOLVED,
        IncidentStatus.CLOSED,
    },
}

# Acknowledging implies the responder has seen the page.
_ACKNOWLEDGING_STATES = {
    IncidentStatus.ACKNOWLEDGED,
    IncidentStatus.INVESTIGATING,
    IncidentStatus.AWAITING_APPROVAL,
    IncidentStatus.REMEDIATING,
    IncidentStatus.VERIFYING,
}
_MUTATING_ROLES = {"admin", "engineer"}
_MAX_TIMELINE_ENTRIES = 200


class IncidentService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.incidents = IncidentRepository(db)
        self.alerts = AlertRepository(db)
        self.services = ServiceRepository(db)
        self.users = UserRepository(db)

    # ------------------------------------------------------------------ reads
    def list_incidents(
        self,
        actor: User,
        *,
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
    ) -> Page[IncidentListItem]:
        result = self.incidents.search(
            organization_id=actor.organization_id,
            query=query,
            status=status,
            severity=severity,
            service_id=service_id,
            assigned_to_id=assigned_to_id,
            active_only=active_only,
            created_from=created_from,
            created_to=created_to,
            sort=sort,
            page=page,
            page_size=page_size,
        )
        users = self._user_map({incident.assigned_to_id for incident in result.items})
        items = [
            IncidentListItem.of(
                incident,
                assigned_to=UserRef.of(users.get(incident.assigned_to_id)),
            )
            for incident in result.items
        ]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_incident(self, actor: User, incident_id: uuid.UUID) -> IncidentDetail:
        return self._detail(self._get_or_404(actor, incident_id))

    def get_timeline(self, actor: User, incident_id: uuid.UUID) -> list[TimelineEntry]:
        incident = self._get_or_404(actor, incident_id)
        actor_ids = {event.actor_id for event in incident.events if event.actor_id}
        users = self._user_map(actor_ids)
        return [
            TimelineEntry.of(event, UserRef.of(users.get(event.actor_id)))
            for event in incident.events
        ]

    # ----------------------------------------------------------------- writes
    def create_incident(
        self, actor: User, payload: IncidentCreate, request: Request | None = None
    ) -> IncidentDetail:
        self._assert_operator(actor)
        service = self._validated_service(actor, payload.service_id)
        assignee = self._validated_assignee(actor, payload.assigned_to_id)

        detected_at = payload.detected_at or utcnow()
        reference = self.incidents.next_reference(ensure_utc(detected_at).year)

        incident = Incident(
            organization_id=actor.organization_id,
            reference=reference,
            title=payload.title,
            description=payload.description,
            severity=str(payload.severity),
            status=IncidentStatus.OPEN,
            source=payload.source.strip() or "manual",
            service_id=service.id if service else None,
            created_by_id=actor.id,
            assigned_to_id=assignee.id if assignee else None,
            detected_at=detected_at,
            impact_summary=payload.impact_summary,
            tags=_clean_tags(payload.tags),
        )
        self.incidents.add(incident)

        self.incidents.add_timeline_event(
            incident,
            event_type="created",
            message=f"Incident {reference} opened by {actor.full_name}",
            actor_id=actor.id,
            data={
                "severity": str(payload.severity),
                "source": incident.source,
                "service": service.name if service else None,
            },
        )
        record_audit(
            self.db,
            action="incident.created",
            entity_type="incident",
            entity_id=incident.id,
            description=f"Incident {reference} created",
            actor=actor,
            request=request,
            data={"severity": str(payload.severity), "service_id": str(incident.service_id or "")},
        )
        self.db.commit()
        return self._detail(self._get_or_404(actor, incident.id))

    def update_incident(
        self,
        actor: User,
        incident_id: uuid.UUID,
        payload: IncidentUpdate,
        request: Request | None = None,
    ) -> IncidentDetail:
        self._assert_operator(actor)
        incident = self._get_or_404(actor, incident_id)
        updates = payload.model_dump(exclude_unset=True)
        changed: list[str] = []

        if "status" in updates and updates["status"] is not None:
            target = str(updates.pop("status"))
            self._apply_status(incident, target, actor, request)

        if "service_id" in updates:
            service = self._validated_service(actor, updates.pop("service_id"))
            new_service_id = service.id if service else None
            if new_service_id != incident.service_id:
                incident.service_id = new_service_id
                changed.append("service")

        if "assigned_to_id" in updates:
            assignee = self._validated_assignee(actor, updates.pop("assigned_to_id"))
            new_assignee_id = assignee.id if assignee else None
            if new_assignee_id != incident.assigned_to_id:
                previous = self._user_map({incident.assigned_to_id}).get(incident.assigned_to_id)
                incident.assigned_to_id = new_assignee_id
                changed.append("assignee")
                self.incidents.add_timeline_event(
                    incident,
                    event_type="assigned",
                    message=(
                        f"Assigned to {assignee.full_name}"
                        if assignee
                        else f"Unassigned (was {previous.full_name if previous else 'nobody'})"
                    ),
                    actor_id=actor.id,
                    data={"assigned_to_id": str(new_assignee_id) if new_assignee_id else None},
                )

        if "severity" in updates and updates["severity"] is not None:
            new_severity = str(updates.pop("severity"))
            if new_severity != incident.severity:
                previous = incident.severity
                incident.severity = new_severity
                changed.append("severity")
                self.incidents.add_timeline_event(
                    incident,
                    event_type="severity_changed",
                    message=f"Severity changed from {previous} to {new_severity}",
                    actor_id=actor.id,
                    data={"from": previous, "to": new_severity},
                )

        for field in ("title", "description", "impact_summary"):
            if field in updates and updates[field] is not None:
                value = updates.pop(field)
                if value != getattr(incident, field):
                    setattr(incident, field, value)
                    changed.append(field)

        if "tags" in updates and updates["tags"] is not None:
            tags = _clean_tags(updates.pop("tags"))
            if tags != list(incident.tags or []):
                incident.tags = tags
                changed.append("tags")

        if changed:
            self.incidents.add_timeline_event(
                incident,
                event_type="fields_updated",
                message=f"Updated {', '.join(sorted(changed))}",
                actor_id=actor.id,
                data={"fields": sorted(changed)},
            )
            record_audit(
                self.db,
                action="incident.updated",
                entity_type="incident",
                entity_id=incident.id,
                description=f"{incident.reference} updated",
                actor=actor,
                request=request,
                data={"fields": sorted(changed)},
            )
        self.db.commit()
        return self._detail(self._get_or_404(actor, incident_id))

    def acknowledge(
        self, actor: User, incident_id: uuid.UUID, request: Request | None = None
    ) -> IncidentDetail:
        self._assert_operator(actor)
        incident = self._get_or_404(actor, incident_id)
        self._apply_status(incident, IncidentStatus.ACKNOWLEDGED, actor, request)
        self.db.commit()
        return self._detail(self._get_or_404(actor, incident_id))

    def start_investigation(
        self, actor: User, incident_id: uuid.UUID, request: Request | None = None
    ) -> IncidentDetail:
        self._assert_operator(actor)
        incident = self._get_or_404(actor, incident_id)
        self._apply_status(incident, IncidentStatus.INVESTIGATING, actor, request)
        self.db.commit()
        return self._detail(self._get_or_404(actor, incident_id))

    def advance_from_agent(
        self,
        actor: User,
        incident_id: uuid.UUID,
        target: str,
        *,
        note: str | None = None,
        request: Request | None = None,
    ) -> None:
        """Move an incident as part of an agent workflow.

        Agent transitions go through the same state machine as human ones, so
        the orchestrator cannot skip a stage that an operator could not skip.
        """
        self._assert_operator(actor)
        incident = self._get_or_404(actor, incident_id)
        self._apply_status(incident, target, actor, request, note=note)
        self.db.flush()

    def resolve(
        self,
        actor: User,
        incident_id: uuid.UUID,
        payload: ResolveIncidentRequest,
        request: Request | None = None,
    ) -> IncidentDetail:
        self._assert_operator(actor)
        incident = self._get_or_404(actor, incident_id)

        if payload.confirmed_root_cause:
            incident.root_cause_summary = payload.confirmed_root_cause.strip()

        note = payload.resolution_note.strip()
        self._apply_status(
            incident,
            IncidentStatus.RESOLVED,
            actor,
            request,
            note=note or None,
        )
        self.db.commit()
        return self._detail(self._get_or_404(actor, incident_id))

    def close(
        self, actor: User, incident_id: uuid.UUID, request: Request | None = None
    ) -> IncidentDetail:
        self._assert_operator(actor)
        incident = self._get_or_404(actor, incident_id)
        if incident.status != IncidentStatus.RESOLVED:
            raise ConflictError(
                "Only resolved incidents can be closed.",
                details={"allowed": [IncidentStatus.RESOLVED]},
            )
        self._apply_status(incident, IncidentStatus.CLOSED, actor, request)
        self.db.commit()
        return self._detail(self._get_or_404(actor, incident_id))

    def reopen(
        self,
        actor: User,
        incident_id: uuid.UUID,
        payload: ReopenIncidentRequest,
        request: Request | None = None,
    ) -> IncidentDetail:
        self._assert_operator(actor)
        incident = self._get_or_404(actor, incident_id)
        if incident.status not in {IncidentStatus.RESOLVED, IncidentStatus.CLOSED}:
            raise ConflictError("Only resolved or closed incidents can be reopened.")
        self._apply_status(
            incident,
            IncidentStatus.OPEN,
            actor,
            request,
            note=payload.reason.strip(),
        )
        self.db.commit()
        return self._detail(self._get_or_404(actor, incident_id))

    def add_note(
        self,
        actor: User,
        incident_id: uuid.UUID,
        payload: AddNoteRequest,
        request: Request | None = None,
    ) -> TimelineEntry:
        self._assert_operator(actor)
        incident = self._get_or_404(actor, incident_id)
        event = self.incidents.add_timeline_event(
            incident,
            event_type="note_added",
            message=payload.message.strip(),
            actor_id=actor.id,
        )
        record_audit(
            self.db,
            action="incident.note_added",
            entity_type="incident",
            entity_id=incident.id,
            description=f"Note added to {incident.reference}",
            actor=actor,
            request=request,
        )
        self.db.commit()
        return TimelineEntry.of(event, UserRef.of(actor))

    # ----------------------------------------------------------------- alerts
    def list_alerts(
        self,
        actor: User,
        *,
        incident_id: uuid.UUID | None = None,
        service_id: uuid.UUID | None = None,
        status: list[str] | None = None,
        severity: list[str] | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Page[AlertResponse]:
        result = self.alerts.search(
            organization_id=actor.organization_id,
            incident_id=incident_id,
            service_id=service_id,
            status=status,
            severity=severity,
            page=page,
            page_size=page_size,
        )
        services = {service.id: service for service in self.services.list_for_org(actor.organization_id)}
        items = [
            AlertResponse.of(alert, ServiceRef.of(services.get(alert.service_id)))
            for alert in result.items
        ]
        return Page.build(items, result.total, result.page, result.page_size)

    def create_alert(
        self, actor: User, payload: AlertCreate, request: Request | None = None
    ) -> AlertResponse:
        """Ingest one alert. Repeat alerts with the same fingerprint are merged.

        Real monitors retry deliveries; without deduplication a single flapping
        check would create hundreds of rows and drown the timeline.
        """
        self._assert_operator(actor)
        service = self._validated_service(actor, payload.service_id)
        incident = None
        if payload.incident_id is not None:
            incident = self._get_or_404(actor, payload.incident_id)
            if service is None and incident.service_id:
                service = self.services.get_for_org(actor.organization_id, incident.service_id)

        fingerprint = _fingerprint(
            str(service.id) if service else "unscoped", payload.name
        )
        existing = self.alerts.find_open_by_fingerprint(actor.organization_id, fingerprint)
        if existing is not None:
            return AlertResponse.of(existing, ServiceRef.of(service))

        alert = Alert(
            organization_id=actor.organization_id,
            incident_id=incident.id if incident else None,
            service_id=service.id if service else None,
            source=payload.source.strip() or "monitoring",
            external_id=payload.external_id,
            name=payload.name.strip(),
            description=payload.description,
            severity=str(payload.severity),
            status=AlertStatus.OPEN,
            fingerprint=fingerprint,
            triggered_at=payload.triggered_at or utcnow(),
            labels=payload.labels,
        )
        self.alerts.add(alert)

        if incident is not None:
            self.incidents.add_timeline_event(
                incident,
                event_type="alert_linked",
                message=f"Alert linked: {alert.name} ({alert.severity})",
                actor_id=actor.id,
                data={"alert_id": str(alert.id), "source": alert.source},
            )
        record_audit(
            self.db,
            action="alert.received",
            entity_type="alert",
            entity_id=alert.id,
            description=f"Alert '{alert.name}' ingested from {alert.source}",
            actor=actor,
            request=request,
            data={"severity": alert.severity, "service_id": str(alert.service_id or "")},
        )
        self.db.commit()
        return AlertResponse.of(alert, ServiceRef.of(service))

    def update_alert(
        self,
        actor: User,
        alert_id: uuid.UUID,
        payload: AlertUpdate,
        request: Request | None = None,
    ) -> AlertResponse:
        self._assert_operator(actor)
        alert = self.alerts.get(alert_id)
        if alert is None or alert.organization_id != actor.organization_id:
            raise NotFoundError("Alert not found.")

        updates = payload.model_dump(exclude_unset=True)
        if "incident_id" in updates and updates["incident_id"] is not None:
            incident = self._get_or_404(actor, updates["incident_id"])
            alert.incident_id = incident.id
            self.incidents.add_timeline_event(
                incident,
                event_type="alert_linked",
                message=f"Alert linked: {alert.name}",
                actor_id=actor.id,
                data={"alert_id": str(alert.id)},
            )

        if "status" in updates and updates["status"] is not None:
            status = str(updates["status"])
            alert.status = status
            if status == AlertStatus.RESOLVED:
                alert.resolved_at = utcnow()
            elif status == AlertStatus.OPEN:
                alert.resolved_at = None

        record_audit(
            self.db,
            action="alert.updated",
            entity_type="alert",
            entity_id=alert.id,
            description=f"Alert '{alert.name}' updated",
            actor=actor,
            request=request,
            data={"fields": sorted(updates)},
        )
        self.db.commit()

        service = (
            self.services.get_for_org(actor.organization_id, alert.service_id)
            if alert.service_id
            else None
        )
        return AlertResponse.of(alert, ServiceRef.of(service))

    # ---------------------------------------------------------------- private
    def _apply_status(
        self,
        incident: Incident,
        target: str,
        actor: User,
        request: Request | None,
        *,
        note: str | None = None,
    ) -> None:
        current = str(incident.status)
        target = str(target)
        if target == current:
            return

        allowed = ALLOWED_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise ConflictError(
                f"Cannot move incident from '{current}' to '{target}'.",
                details={"from": current, "allowed": sorted(allowed)},
            )

        now = utcnow()
        incident.status = target
        if target in _ACKNOWLEDGING_STATES and incident.acknowledged_at is None:
            incident.acknowledged_at = now
        if target == IncidentStatus.RESOLVED:
            incident.resolved_at = now
        if target == IncidentStatus.CLOSED:
            incident.closed_at = now
        if target == IncidentStatus.OPEN:
            # Reopened: the incident is live again, so clear the terminal stamps.
            incident.resolved_at = None
            incident.closed_at = None

        message = f"Status changed from {current} to {target}"
        if note:
            message = f"{message} — {note}"
        self.incidents.add_timeline_event(
            incident,
            event_type="status_changed",
            message=message,
            actor_id=actor.id,
            data={"from": current, "to": target, "note": note},
        )
        record_audit(
            self.db,
            action="incident.status_changed",
            entity_type="incident",
            entity_id=incident.id,
            description=f"{incident.reference}: {current} -> {target}",
            actor=actor,
            request=request,
            data={"from": current, "to": target},
        )

    def _detail(self, incident: Incident) -> IncidentDetail:
        actor_ids = {incident.assigned_to_id, incident.created_by_id}
        actor_ids.update(event.actor_id for event in incident.events if event.actor_id)
        users = self._user_map(actor_ids)

        timeline = [
            TimelineEntry.of(event, UserRef.of(users.get(event.actor_id)))
            for event in incident.events[-_MAX_TIMELINE_ENTRIES:]
        ]
        return IncidentDetail.of(
            incident,
            timeline=timeline,
            alerts=list(incident.alerts),
            assigned_to=UserRef.of(users.get(incident.assigned_to_id)),
            created_by=UserRef.of(users.get(incident.created_by_id)),
            latest=self.incidents.latest_ids(incident.id),
        )

    def _get_or_404(self, actor: User, incident_id: uuid.UUID) -> Incident:
        incident = self.incidents.get_for_org(actor.organization_id, incident_id)
        if incident is None:
            raise NotFoundError("Incident not found.")
        return incident

    def _user_map(self, user_ids: set[uuid.UUID | None]) -> dict[uuid.UUID, User]:
        ids = {user_id for user_id in user_ids if user_id is not None}
        if not ids:
            return {}
        return {user.id: user for user in self.users.by_ids(ids)}

    def _validated_service(self, actor: User, service_id: uuid.UUID | None):
        if service_id is None:
            return None
        service = self.services.get_for_org(actor.organization_id, service_id)
        if service is None:
            raise NotFoundError("Service not found.")
        return service

    def _validated_assignee(self, actor: User, user_id: uuid.UUID | None) -> User | None:
        if user_id is None:
            return None
        assignee = self.users.get(user_id)
        if assignee is None or assignee.organization_id != actor.organization_id:
            raise NotFoundError("User not found.")
        if not assignee.is_active:
            raise UnprocessableError("Inactive users cannot be assigned incidents.")
        return assignee

    def _assert_operator(self, actor: User) -> None:
        if actor.role_names.isdisjoint(_MUTATING_ROLES):
            raise PermissionDeniedError(
                "Only administrators and engineers can modify incidents."
            )


def _fingerprint(scope: str, name: str) -> str:
    key = f"{scope}:{' '.join(name.lower().split())}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _clean_tags(tags: list[str]) -> list[str]:
    seen: list[str] = []
    for tag in tags:
        value = " ".join(tag.strip().split())[:40]
        if value and value.lower() not in {item.lower() for item in seen}:
            seen.append(value)
    return seen[:20]


# Re-exported for callers that validate severities from free-form input.
VALID_SEVERITIES = {str(severity) for severity in Severity}
