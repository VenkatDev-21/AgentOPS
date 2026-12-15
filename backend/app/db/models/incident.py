"""Incident, alert and incident timeline models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin, utcnow
from app.db.models.enums import AlertStatus, IncidentStatus, Severity

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.db.models.service import Service


class Incident(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "incidents"
    __table_args__ = (
        Index("ix_incidents_org_status", "organization_id", "status"),
        Index("ix_incidents_org_severity", "organization_id", "severity"),
        Index("ix_incidents_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reference: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default=Severity.MEDIUM)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=IncidentStatus.OPEN)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL"), index=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    assigned_to_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )

    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    impact_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    root_cause_summary: Mapped[str | None] = mapped_column(Text)
    root_cause_confidence: Mapped[float | None] = mapped_column(Float)
    tags: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    service: Mapped[Service | None] = relationship(back_populates="incidents")
    events: Mapped[list[IncidentEvent]] = relationship(
        back_populates="incident", cascade="all, delete-orphan", order_by="IncidentEvent.created_at"
    )
    alerts: Mapped[list[Alert]] = relationship(back_populates="incident")

    @property
    def is_active(self) -> bool:
        return self.status not in {
            IncidentStatus.RESOLVED,
            IncidentStatus.CLOSED,
            IncidentStatus.FAILED,
        }


class IncidentEvent(Base, UUIDPrimaryKeyMixin):
    """Append-only incident timeline entry."""

    __tablename__ = "incident_events"
    __table_args__ = (Index("ix_incident_events_incident_created", "incident_id", "created_at"),)

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False, default="system")
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    incident: Mapped[Incident] = relationship(back_populates="events")


class Alert(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "alerts"
    __table_args__ = (
        Index("ix_alerts_org_status", "organization_id", "status"),
        Index("ix_alerts_org_triggered", "organization_id", "triggered_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), index=True
    )
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL"), index=True
    )
    source: Mapped[str] = mapped_column(String(80), nullable=False, default="monitoring")
    external_id: Mapped[str | None] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default=Severity.MEDIUM)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=AlertStatus.OPEN)
    # Stable hash of (service, alert name, minute bucket); used for deduplication.
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    labels: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    incident: Mapped[Incident | None] = relationship(back_populates="alerts")
