"""Report endpoints: list, generate, read and download (md/csv/pdf)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, status

from app.api.deps import CurrentUser, DbSession, OperatorUser
from app.schemas.common import Page
from app.schemas.report import ReportGenerateRequest, ReportListItem, ReportResponse
from app.services.report_service import ReportService

router = APIRouter(prefix="/reports", tags=["reports"])

_FORMAT_PATTERN = "^(md|markdown|csv|pdf)$"


@router.get("", response_model=Page[ReportListItem], summary="Search reports")
def list_reports(
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=160)] = None,
    incident_id: uuid.UUID | None = None,
    report_type: Annotated[str | None, Query(max_length=32)] = None,
    report_status: Annotated[str | None, Query(alias="status", max_length=16)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[ReportListItem]:
    return ReportService(db).list_reports(
        user,
        incident_id=incident_id,
        report_type=report_type,
        status=report_status,
        query=q,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/latest",
    response_model=ReportResponse,
    summary="Latest report for an incident",
)
def get_latest_report(
    incident_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> ReportResponse:
    return ReportService(db).latest_for_incident(user, incident_id)


@router.post(
    "",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a post-incident report",
)
def generate_report(
    payload: ReportGenerateRequest,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> ReportResponse:
    return ReportService(db).generate(user, payload, request)


@router.get("/{report_id}", response_model=ReportResponse, summary="Report detail")
def get_report(report_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ReportResponse:
    return ReportService(db).get_report(user, report_id)


@router.get(
    "/{report_id}/download",
    summary="Download a report as Markdown, CSV or PDF",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}, "text/csv": {}, "text/markdown": {}}}},
)
def download_report(
    report_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    fmt: Annotated[str, Query(alias="format", pattern=_FORMAT_PATTERN)] = "pdf",
) -> Response:
    payload, content_type, filename = ReportService(db).export(user, report_id, fmt)
    return Response(
        content=payload,
        media_type=content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
