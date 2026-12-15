"""Log source, event and ingestion schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.db.models.log import LogEvent, LogSource


class LogSourceResponse(BaseModel):
    id: uuid.UUID
    name: str
    source_type: str
    original_filename: str | None
    file_format: str
    size_bytes: int
    checksum: str | None
    status: str
    event_count: int
    parsed_count: int
    skipped_count: int
    error_message: str | None
    is_sample: bool
    created_at: datetime

    @classmethod
    def of(cls, source: LogSource) -> LogSourceResponse:
        return cls(
            id=source.id,
            name=source.name,
            source_type=source.source_type,
            original_filename=source.original_filename,
            file_format=source.file_format,
            size_bytes=source.size_bytes,
            checksum=source.checksum,
            status=source.status,
            event_count=source.event_count,
            parsed_count=source.parsed_count,
            skipped_count=source.skipped_count,
            error_message=source.error_message,
            is_sample=source.is_sample,
            created_at=source.created_at,
        )


class LogEventResponse(BaseModel):
    id: uuid.UUID
    log_source_id: uuid.UUID | None
    incident_id: uuid.UUID | None
    timestamp: datetime
    level: str
    service_name: str | None
    hostname: str | None
    source: str
    message: str
    correlation_id: str | None
    request_id: str | None
    fingerprint: str
    extra: dict
    is_sample: bool

    @classmethod
    def of(cls, event: LogEvent) -> LogEventResponse:
        return cls(
            id=event.id,
            log_source_id=event.log_source_id,
            incident_id=event.incident_id,
            timestamp=event.timestamp,
            level=event.level,
            service_name=event.service_name,
            hostname=event.hostname,
            source=event.source,
            message=event.message,
            correlation_id=event.correlation_id,
            request_id=event.request_id,
            fingerprint=event.fingerprint,
            extra=event.extra or {},
            is_sample=event.is_sample,
        )


class LogUploadSummary(BaseModel):
    source: LogSourceResponse
    redaction_counts: dict[str, int] = Field(default_factory=dict)
    truncated: bool = False
    filename: str


class LogStats(BaseModel):
    total_events: int
    by_level: dict[str, int]
    top_services: list[dict]
    top_patterns: list[dict]
