"""Generated incident reports."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import ReportStatus

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.db.models.incident import Incident


class IncidentReport(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "incident_reports"
    __table_args__ = (
        UniqueConstraint("incident_id", "version", name="uq_report_incident_version"),
        Index("ix_incident_reports_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )
    report_type: Mapped[str] = mapped_column(String(32), nullable=False, default="post_incident")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ReportStatus.DRAFT)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Structured report sections (overview, impact, timeline, hypotheses, ...).
    content: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    content_markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    generated_by_agent: Mapped[str] = mapped_column(String(40), nullable=False, default="reporting")
    generated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    incident: Mapped[Incident] = relationship()
