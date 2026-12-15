"""Log ingestion: format detection, parsing, redaction, storage and search.

Rules that make this safe and predictable:

* The raw file is never written to disk — parsing happens in memory, so a
  credential cannot survive in an upload directory.
* Every message and JSON value passes through the redactor *before* the ORM
  object is created.
* A single upload is capped (file size in settings, event count below) because
  the API is synchronous and memory is not infinite.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFoundError, PermissionDeniedError, UnprocessableError
from app.core.redaction import merge_counts, redact, redact_mapping
from app.core.timeutils import ensure_utc, utcnow
from app.db.models.enums import LogLevel, LogSourceStatus
from app.db.models.identity import User
from app.db.models.incident import Incident
from app.db.models.log import LogEvent, LogSource
from app.repositories.incidents import IncidentRepository
from app.repositories.logs import LogEventRepository, LogSourceRepository
from app.schemas.common import Page
from app.schemas.log import LogEventResponse, LogSourceResponse, LogStats, LogUploadSummary
from app.services.audit_service import record_audit

MAX_EVENTS_PER_UPLOAD = 20_000
MAX_MESSAGE_CHARS = 4_000

_TS_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?(?:Z|[+-]\d{2}:?\d{2})?"
)
_LEVEL_RE = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|CRITICAL|FATAL)\b", re.I)
_SERVICE_RE = re.compile(r"(?i)\bservice[=:]\s*([\w.\-]+)")
# Many platforms emit the component as a leading bracket: ``[checkout] ERROR``.
_SERVICE_BRACKET_RE = re.compile(r"\[([\w.\-]{2,40})\]")
_LEVELS = {
    "TRACE": LogLevel.DEBUG,
    "DEBUG": LogLevel.DEBUG,
    "INFO": LogLevel.INFO,
    "NOTICE": LogLevel.INFO,
    "WARN": LogLevel.WARNING,
    "WARNING": LogLevel.WARNING,
    "ERROR": LogLevel.ERROR,
    "CRITICAL": LogLevel.CRITICAL,
    "FATAL": LogLevel.CRITICAL,
}
_TS_FIELDS = ("timestamp", "time", "@timestamp", "ts", "datetime", "date")
_LEVEL_FIELDS = ("level", "severity", "loglevel", "log_level", "status")
_MESSAGE_FIELDS = ("message", "msg", "event", "log", "text", "body")
_SERVICE_FIELDS = ("service", "service_name", "app", "application", "component")
_HOST_FIELDS = ("host", "hostname", "instance", "node")
_CORRELATION_FIELDS = ("correlation_id", "trace_id", "traceId", "correlationId")
_REQUEST_FIELDS = ("request_id", "requestId", "req_id")


@dataclass
class ParsedEvent:
    timestamp: datetime
    level: str
    message: str
    service_name: str | None = None
    hostname: str | None = None
    correlation_id: str | None = None
    request_id: str | None = None
    ip_address: str | None = None
    extra: dict = field(default_factory=dict)


class LogService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.sources = LogSourceRepository(db)
        self.events = LogEventRepository(db)

    # ------------------------------------------------------------------ reads
    def list_sources(self, actor: User, *, page: int = 1, page_size: int = 50) -> Page[LogSourceResponse]:
        result = self.sources.search(
            organization_id=actor.organization_id, page=page, page_size=page_size
        )
        items = [LogSourceResponse.of(source) for source in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_source(self, actor: User, source_id: uuid.UUID) -> LogSourceResponse:
        return LogSourceResponse.of(self._source_or_404(actor, source_id))

    def search_events(
        self,
        actor: User,
        *,
        query: str | None = None,
        level: list[str] | None = None,
        service_name: str | None = None,
        log_source_id: uuid.UUID | None = None,
        incident_id: uuid.UUID | None = None,
        correlation_id: str | None = None,
        time_from: datetime | None = None,
        time_to: datetime | None = None,
        order: str = "desc",
        page: int = 1,
        page_size: int = 50,
    ) -> Page[LogEventResponse]:
        result = self.events.search(
            organization_id=actor.organization_id,
            query=query,
            level=[str(item) for item in level] if level else None,
            service_name=service_name,
            log_source_id=log_source_id,
            incident_id=incident_id,
            correlation_id=correlation_id,
            time_from=time_from,
            time_to=time_to,
            order=order,
            page=page,
            page_size=page_size,
        )
        items = [LogEventResponse.of(event) for event in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def stats(self, actor: User) -> LogStats:
        organization_id = actor.organization_id
        counts = self.events.level_counts(organization_id)
        by_level = {str(level): 0 for level in LogLevel}
        by_level.update(counts)
        return LogStats(
            total_events=sum(counts.values()),
            by_level=by_level,
            top_services=self.events.top_services(organization_id),
            top_patterns=self.events.top_patterns(organization_id),
        )

    def services(self, actor: User) -> list[str]:
        return self.events.distinct_services(actor.organization_id)

    # ----------------------------------------------------------------- writes
    def ingest(
        self,
        actor: User,
        *,
        filename: str,
        raw: bytes,
        name: str | None = None,
        service_name: str | None = None,
        incident_id: uuid.UUID | None = None,
        request: Request | None = None,
    ) -> LogUploadSummary:
        self._assert_operator(actor)
        extension = Path(filename).suffix.lower()
        if extension not in settings.allowed_log_extensions:
            raise UnprocessableError(
                f"Unsupported file type '{extension or 'unknown'}'. "
                f"Allowed: {', '.join(settings.allowed_log_extensions)}."
            )
        if not raw:
            raise UnprocessableError("The uploaded file is empty.")
        limit = settings.max_upload_mb * 1024 * 1024
        if len(raw) > limit:
            raise UnprocessableError(
                f"File is larger than the {settings.max_upload_mb} MB upload limit."
            )

        file_format = extension.lstrip(".")
        linked_incident = self._validated_incident(actor, incident_id)
        # An explicit selection wins: the operator knows which service produced
        # the file, even when the lines themselves carry no service field.
        tagged_service = (service_name or "").strip()[:120] or None
        text = self._decode(raw)
        parsed, skipped, truncated = parse_logs(text, file_format)

        source = LogSource(
            organization_id=actor.organization_id,
            name=(name or Path(filename).stem)[:200],
            source_type="upload",
            original_filename=filename[:255],
            file_format=file_format,
            size_bytes=len(raw),
            checksum=hashlib.sha256(raw).hexdigest(),
            uploaded_by_id=actor.id,
            status=LogSourceStatus.PARSED,
            event_count=len(parsed),
            parsed_count=len(parsed),
            skipped_count=skipped,
        )
        self.sources.add(source)

        redaction_counts: dict[str, int] = {}
        events: list[LogEvent] = []
        for item in parsed:
            message = redact(item.message[:MAX_MESSAGE_CHARS])
            merge_counts(redaction_counts, message.counts)
            extra, extra_counts = redact_mapping(item.extra)
            merge_counts(redaction_counts, extra_counts)
            event_service = (tagged_service or item.service_name) or None
            events.append(
                LogEvent(
                    organization_id=actor.organization_id,
                    log_source_id=source.id,
                    incident_id=linked_incident.id if linked_incident else None,
                    timestamp=item.timestamp,
                    level=item.level,
                    service_name=event_service,
                    hostname=item.hostname,
                    source=file_format,
                    message=message.text,
                    correlation_id=item.correlation_id,
                    request_id=item.request_id,
                    ip_address=item.ip_address,
                    fingerprint=_fingerprint(item.level, message.text),
                    search_text=_search_text(
                        message.text, event_service, item.level, item.hostname
                    ),
                    extra=extra or {},
                )
            )
        if events:
            self.db.add_all(events)

        if not parsed:
            source.status = LogSourceStatus.FAILED
            source.error_message = "No parsable log lines were found in this file."
        elif skipped:
            source.status = LogSourceStatus.PARTIAL
            source.error_message = f"{skipped} line(s) could not be parsed and were skipped."

        record_audit(
            self.db,
            action="log_source.ingested",
            entity_type="log_source",
            entity_id=source.id,
            description=f"Log file '{filename}' ingested ({len(parsed)} events)",
            actor=actor,
            request=request,
            data={
                "format": file_format,
                "events": len(parsed),
                "skipped": skipped,
                "redactions": sum(redaction_counts.values()),
                "service_name": tagged_service,
                "incident_id": str(linked_incident.id) if linked_incident else None,
            },
        )
        self.db.commit()
        return LogUploadSummary(
            source=LogSourceResponse.of(source),
            redaction_counts=redaction_counts,
            truncated=truncated,
            filename=filename,
        )

    def delete_source(self, actor: User, source_id: uuid.UUID, request: Request | None = None) -> None:
        if actor.role_names.isdisjoint({"admin"}):
            raise PermissionDeniedError("Only administrators can delete ingested logs.")
        source = self._source_or_404(actor, source_id)
        name = source.name
        self.sources.delete(source)
        record_audit(
            self.db,
            action="log_source.deleted",
            entity_type="log_source",
            entity_id=source_id,
            description=f"Log source '{name}' and its events deleted",
            actor=actor,
            request=request,
        )
        self.db.commit()

    # ---------------------------------------------------------------- private
    def _validated_incident(self, actor: User, incident_id: uuid.UUID | None) -> Incident | None:
        if incident_id is None:
            return None
        incident = IncidentRepository(self.db).get_for_org(actor.organization_id, incident_id)
        if incident is None:
            raise NotFoundError("Incident not found.")
        return incident

    def _source_or_404(self, actor: User, source_id: uuid.UUID) -> LogSource:
        source = self.sources.get_for_org(actor.organization_id, source_id)
        if source is None:
            raise NotFoundError("Log source not found.")
        return source

    def _assert_operator(self, actor: User) -> None:
        if actor.role_names.isdisjoint({"admin", "engineer"}):
            raise PermissionDeniedError("Only administrators and engineers can upload logs.")

    @staticmethod
    def _decode(raw: bytes) -> str:
        for encoding in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        raise UnprocessableError("The file could not be decoded as text.")


def parse_logs(text: str, file_format: str) -> tuple[list[ParsedEvent], int, bool]:
    """Parse ``text`` into events. Returns (events, skipped, truncated)."""
    if file_format == "json":
        records = _json_records(text)
        if records is None:
            raise UnprocessableError("The file is not valid JSON.")
        events: list[ParsedEvent] = []
        skipped = 0
        for record in records[:MAX_EVENTS_PER_UPLOAD]:
            event = _event_from_mapping(record)
            if event is None:
                skipped += 1
            else:
                events.append(event)
        return events, skipped, len(records) > MAX_EVENTS_PER_UPLOAD
    if file_format == "csv":
        return _parse_csv(text)
    return _parse_lines(text)


def _parse_lines(text: str) -> tuple[list[ParsedEvent], int, bool]:
    events: list[ParsedEvent] = []
    skipped = 0
    truncated = False
    for line in text.splitlines():
        if not line.strip():
            continue
        if len(events) >= MAX_EVENTS_PER_UPLOAD:
            truncated = True
            break
        event = _event_from_line(line)
        if event is None:
            skipped += 1
        else:
            events.append(event)
    return events, skipped, truncated


def _event_from_line(line: str) -> ParsedEvent | None:
    if len(line) > 20_000:
        line = line[:20_000]
    timestamp = None
    match = _TS_RE.search(line)
    if match:
        timestamp = _parse_datetime(match.group(0))
        line = line[: match.start()] + " " + line[match.end() :]

    level = LogLevel.INFO
    level_match = _LEVEL_RE.search(line)
    if level_match:
        level = _LEVELS.get(level_match.group(1).upper(), LogLevel.INFO)
        line = line[: level_match.start()] + " " + line[level_match.end() :]

    service_match = _SERVICE_RE.search(line)
    service = service_match.group(1) if service_match else None
    if service is None:
        # Fall back to a bracketed component name, but never a timestamp or a
        # level token (``[2026-01-01T...]`` or ``[ERROR]``).
        for candidate in _SERVICE_BRACKET_RE.findall(line):
            if _TS_RE.fullmatch(candidate.strip()):
                continue
            if candidate.upper() in _LEVELS:
                continue
            service = candidate
            break

    message = " ".join(line.split())
    if not message:
        return None
    return ParsedEvent(
        timestamp=timestamp or utcnow(),
        level=str(level),
        message=message,
        service_name=service,
        hostname=None,
    )


def _json_records(text: str) -> list[dict] | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("events", "logs", "records", "entries"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [payload]
    return None


def _parse_csv(text: str) -> tuple[list[ParsedEvent], int, bool]:
    reader = csv.DictReader(io.StringIO(text))
    events: list[ParsedEvent] = []
    skipped = 0
    truncated = False
    for row in reader:
        if len(events) >= MAX_EVENTS_PER_UPLOAD:
            truncated = True
            break
        event = _event_from_mapping({k: v for k, v in row.items() if k})
        if event is None:
            skipped += 1
        else:
            events.append(event)
    return events, skipped, truncated


def _event_from_mapping(record: dict) -> ParsedEvent | None:
    lowered = {str(key).lower(): value for key, value in record.items()}
    message = next(
        (str(lowered[key]) for key in _MESSAGE_FIELDS if lowered.get(key) not in (None, "")),
        None,
    )
    if not message:
        return None
    timestamp = None
    for key in _TS_FIELDS:
        if lowered.get(key) not in (None, ""):
            timestamp = _parse_datetime(lowered[key])
            if timestamp:
                break

    raw_level = next((lowered[key] for key in _LEVEL_FIELDS if lowered.get(key)), "INFO")
    level = _LEVELS.get(str(raw_level).upper(), LogLevel.INFO)

    service = next((lowered[key] for key in _SERVICE_FIELDS if lowered.get(key)), None)
    host = next((lowered[key] for key in _HOST_FIELDS if lowered.get(key)), None)
    correlation = next((lowered[key] for key in _CORRELATION_FIELDS if lowered.get(key)), None)
    request_id = next((lowered[key] for key in _REQUEST_FIELDS if lowered.get(key)), None)

    known = {
        *_TS_FIELDS,
        *_LEVEL_FIELDS,
        *_MESSAGE_FIELDS,
        *_SERVICE_FIELDS,
        *_HOST_FIELDS,
        *_CORRELATION_FIELDS,
        *_REQUEST_FIELDS,
    }
    extra = {key: value for key, value in record.items() if str(key).lower() not in known}

    return ParsedEvent(
        timestamp=timestamp or utcnow(),
        level=str(level),
        message=message,
        service_name=str(service)[:120] if service else None,
        hostname=str(host)[:120] if host else None,
        correlation_id=str(correlation)[:120] if correlation else None,
        request_id=str(request_id)[:120] if request_id else None,
        extra=extra,
    )


def _parse_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return ensure_utc(value)
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1_000_000_000_000 else value
        try:
            return datetime.fromtimestamp(seconds, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        candidate = value.strip().replace(",", ".")
        if candidate.endswith("Z"):
            candidate = candidate[:-1] + "+00:00"
        try:
            return ensure_utc(datetime.fromisoformat(candidate))
        except ValueError:
            return None
    return None


def _fingerprint(level: str, message: str) -> str:
    # Digits, UUIDs and hex ids are normalised so repeated errors collapse.
    normalised = re.sub(r"\b[0-9a-f]{8,}\b|[0-9]+", "#", message.lower())[:500]
    return hashlib.sha256(f"{level}:{normalised}".encode()).hexdigest()


def _search_text(message: str, service: str | None, level: str, host: str | None) -> str:
    return " ".join(part for part in (message, service or "", level, host or "") if part).lower()
