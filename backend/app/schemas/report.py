"""Report listing, detail and export schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.db.models.report import IncidentReport


class ReportListItem(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    agent_run_id: uuid.UUID | None
    report_type: str
    status: str
    title: str
    summary: str
    version: int
    generated_by_agent: str
    is_sample: bool
    created_at: datetime

    @classmethod
    def of(cls, report: IncidentReport) -> ReportListItem:
        return cls(
            id=report.id,
            incident_id=report.incident_id,
            agent_run_id=report.agent_run_id,
            report_type=report.report_type,
            status=report.status,
            title=report.title,
            summary=report.summary,
            version=report.version,
            generated_by_agent=report.generated_by_agent,
            is_sample=report.is_sample,
            created_at=report.created_at,
        )


class ReportResponse(ReportListItem):
    content: dict
    content_markdown: str
    generated_by_id: uuid.UUID | None
    updated_at: datetime

    @classmethod
    def of(cls, report: IncidentReport) -> ReportResponse:
        base = ReportListItem.of(report)
        return cls(
            **base.model_dump(),
            content=report.content or {},
            content_markdown=report.content_markdown,
            generated_by_id=report.generated_by_id,
            updated_at=report.updated_at,
        )


class ReportGenerateRequest(BaseModel):
    incident_id: uuid.UUID
    report_type: str = "post_incident"
    title: str | None = None
    include_timeline: bool = True
    include_evidence: bool = True


class ExportFormat(BaseModel):
    format: str
    content_type: str
    filename: str


__all__ = [
    "ExportFormat",
    "ReportGenerateRequest",
    "ReportListItem",
    "ReportResponse",
]
