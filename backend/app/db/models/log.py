"""Log ingestion models: uploaded sources and normalised events."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin, utcnow
from app.db.models.enums import LogLevel, LogSourceStatus


class LogSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One uploaded file (or synthesised demo source) that produced events."""

    __tablename__ = "log_sources"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False, default="upload")
    original_filename: Mapped[str | None] = mapped_column(String(255))
    file_format: Mapped[str] = mapped_column(String(16), nullable=False, default="txt")
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    checksum: Mapped[str | None] = mapped_column(String(64), index=True)
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=LogSourceStatus.PENDING)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    parsed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    events: Mapped[list[LogEvent]] = relationship(
        back_populates="log_source", cascade="all, delete-orphan", passive_deletes=True
    )


class LogEvent(Base, UUIDPrimaryKeyMixin):
    """A single normalised log line.

    Timestamps come from the log content itself, not upload time, so ordering
    and time-window queries reflect the incident rather than the ingestion.
    """

    __tablename__ = "log_events"
    __table_args__ = (
        Index("ix_log_events_org_timestamp", "organization_id", "timestamp"),
        Index("ix_log_events_org_level", "organization_id", "level"),
        Index("ix_log_events_org_service", "organization_id", "service_name"),
        Index("ix_log_events_correlation", "organization_id", "correlation_id"),
        Index("ix_log_events_fingerprint", "organization_id", "fingerprint"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    log_source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("log_sources.id", ondelete="CASCADE"), index=True
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), index=True
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    level: Mapped[str] = mapped_column(String(12), nullable=False, default=LogLevel.INFO)
    service_name: Mapped[str | None] = mapped_column(String(120))
    hostname: Mapped[str | None] = mapped_column(String(120))
    source: Mapped[str] = mapped_column(String(80), nullable=False, default="application")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(120))
    request_id: Mapped[str | None] = mapped_column(String(120))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    # De-duplication / repeated-error detection: hash of normalised message.
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    extra: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    log_source: Mapped[LogSource | None] = relationship(back_populates="events")

    @property
    def source_label(self) -> str:
        """Human readable source name used by API serialisers."""
        return self.source
