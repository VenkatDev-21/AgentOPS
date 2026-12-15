"""Incident endpoints: lifecycle, timeline and notes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import CurrentUser, DbSession, OperatorUser
from app.schemas.common import Page
from app.schemas.incident import (
    AddNoteRequest,
    IncidentCreate,
    IncidentDetail,
    IncidentListItem,
    IncidentUpdate,
    ReopenIncidentRequest,
    ResolveIncidentRequest,
    TimelineEntry,
)
from app.services.incident_service import IncidentService

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("", response_model=Page[IncidentListItem], summary="Search incidents")
def list_incidents(
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=160)] = None,
    incident_status: Annotated[
        list[str] | None,
        Query(
            alias="status",
            description="Repeatable filter, e.g. status=open&status=investigating",
        ),
    ] = None,
    severity: Annotated[list[str] | None, Query()] = None,
    service_id: uuid.UUID | None = None,
    assigned_to_id: uuid.UUID | None = None,
    active_only: bool = False,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    sort: Annotated[str, Query(pattern="^(priority|newest|oldest|severity)$")] = "priority",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[IncidentListItem]:
    return IncidentService(db).list_incidents(
        user,
        query=q,
        status=incident_status,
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


@router.post(
    "",
    response_model=IncidentDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Declare an incident",
)
def create_incident(
    payload: IncidentCreate, request: Request, user: OperatorUser, db: DbSession
) -> IncidentDetail:
    return IncidentService(db).create_incident(user, payload, request)


@router.get("/{incident_id}", response_model=IncidentDetail, summary="Incident detail")
def get_incident(
    incident_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> IncidentDetail:
    return IncidentService(db).get_incident(user, incident_id)


@router.patch("/{incident_id}", response_model=IncidentDetail, summary="Update an incident")
def update_incident(
    incident_id: uuid.UUID,
    payload: IncidentUpdate,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> IncidentDetail:
    return IncidentService(db).update_incident(user, incident_id, payload, request)


@router.get(
    "/{incident_id}/timeline",
    response_model=list[TimelineEntry],
    summary="Full incident timeline",
)
def get_timeline(
    incident_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> list[TimelineEntry]:
    return IncidentService(db).get_timeline(user, incident_id)


@router.post(
    "/{incident_id}/acknowledge",
    response_model=IncidentDetail,
    summary="Acknowledge an incident",
)
def acknowledge_incident(
    incident_id: uuid.UUID, request: Request, user: OperatorUser, db: DbSession
) -> IncidentDetail:
    return IncidentService(db).acknowledge(user, incident_id, request)


@router.post(
    "/{incident_id}/investigate",
    response_model=IncidentDetail,
    summary="Move an incident into investigation",
)
def investigate_incident(
    incident_id: uuid.UUID, request: Request, user: OperatorUser, db: DbSession
) -> IncidentDetail:
    return IncidentService(db).start_investigation(user, incident_id, request)


@router.post(
    "/{incident_id}/resolve",
    response_model=IncidentDetail,
    summary="Resolve an incident",
)
def resolve_incident(
    incident_id: uuid.UUID,
    payload: ResolveIncidentRequest,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> IncidentDetail:
    return IncidentService(db).resolve(user, incident_id, payload, request)


@router.post(
    "/{incident_id}/close",
    response_model=IncidentDetail,
    summary="Close a resolved incident",
)
def close_incident(
    incident_id: uuid.UUID, request: Request, user: OperatorUser, db: DbSession
) -> IncidentDetail:
    return IncidentService(db).close(user, incident_id, request)


@router.post(
    "/{incident_id}/reopen",
    response_model=IncidentDetail,
    summary="Reopen a resolved or closed incident",
)
def reopen_incident(
    incident_id: uuid.UUID,
    payload: ReopenIncidentRequest,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> IncidentDetail:
    return IncidentService(db).reopen(user, incident_id, payload, request)


@router.post(
    "/{incident_id}/notes",
    response_model=TimelineEntry,
    status_code=status.HTTP_201_CREATED,
    summary="Append a note to the timeline",
)
def add_note(
    incident_id: uuid.UUID,
    payload: AddNoteRequest,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> TimelineEntry:
    return IncidentService(db).add_note(user, incident_id, payload, request)
