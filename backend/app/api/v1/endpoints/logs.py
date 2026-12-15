"""Log ingestion and search endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile, status

from app.api.deps import AdminUser, CurrentUser, DbSession, OperatorUser
from app.schemas.common import Page
from app.schemas.log import LogEventResponse, LogSourceResponse, LogStats, LogUploadSummary
from app.services.log_service import LogService

router = APIRouter(prefix="/logs", tags=["logs"])


@router.post(
    "/upload",
    response_model=LogUploadSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and parse a log file",
)
def upload_log(
    request: Request,
    user: OperatorUser,
    db: DbSession,
    file: Annotated[UploadFile, File(description="TXT, LOG, JSON or CSV log file")],
    name: Annotated[str | None, Form(max_length=200)] = None,
    service_name: Annotated[
        str | None,
        Form(max_length=120, description="Service the file belongs to when lines omit it"),
    ] = None,
    incident_id: Annotated[
        uuid.UUID | None,
        Form(description="Attach the ingested events to an incident"),
    ] = None,
) -> LogUploadSummary:
    raw = file.file.read()
    return LogService(db).ingest(
        user,
        filename=file.filename or "upload.log",
        raw=raw,
        name=name,
        service_name=service_name,
        incident_id=incident_id,
        request=request,
    )


@router.get("/sources", response_model=Page[LogSourceResponse], summary="List ingested sources")
def list_sources(
    user: CurrentUser,
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[LogSourceResponse]:
    return LogService(db).list_sources(user, page=page, page_size=page_size)


@router.get("/sources/{source_id}", response_model=LogSourceResponse, summary="Source detail")
def get_source(source_id: uuid.UUID, user: CurrentUser, db: DbSession) -> LogSourceResponse:
    return LogService(db).get_source(user, source_id)


@router.delete(
    "/sources/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a source and its events (admin)",
)
def delete_source(
    source_id: uuid.UUID, request: Request, user: AdminUser, db: DbSession
) -> Response:
    LogService(db).delete_source(user, source_id, request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/events", response_model=Page[LogEventResponse], summary="Search log events")
def search_events(
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=200)] = None,
    level: Annotated[list[str] | None, Query()] = None,
    service_name: Annotated[str | None, Query(max_length=120)] = None,
    log_source_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    correlation_id: Annotated[str | None, Query(max_length=120)] = None,
    time_from: datetime | None = None,
    time_to: datetime | None = None,
    order: Annotated[str, Query(pattern="^(asc|desc)$")] = "desc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[LogEventResponse]:
    return LogService(db).search_events(
        user,
        query=q,
        level=level,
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


@router.get("/stats", response_model=LogStats, summary="Aggregated log statistics")
def log_stats(user: CurrentUser, db: DbSession) -> LogStats:
    return LogService(db).stats(user)


@router.get("/services", response_model=list[str], summary="Service names present in logs")
def log_services(user: CurrentUser, db: DbSession) -> list[str]:
    return LogService(db).services(user)
