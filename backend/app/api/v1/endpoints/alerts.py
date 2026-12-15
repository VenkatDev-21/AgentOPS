"""Alert ingestion endpoints (deduplicated on a stable fingerprint)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import CurrentUser, DbSession, OperatorUser
from app.schemas.common import Page
from app.schemas.incident import AlertCreate, AlertResponse, AlertUpdate
from app.services.incident_service import IncidentService

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=Page[AlertResponse], summary="List alerts")
def list_alerts(
    user: CurrentUser,
    db: DbSession,
    incident_id: uuid.UUID | None = None,
    service_id: uuid.UUID | None = None,
    alert_status: Annotated[
        list[str] | None, Query(alias="status", pattern="^(open|acknowledged|resolved)$")
    ] = None,
    severity: Annotated[
        list[str] | None, Query(pattern="^(critical|high|medium|low|info)$")
    ] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[AlertResponse]:
    return IncidentService(db).list_alerts(
        user,
        incident_id=incident_id,
        service_id=service_id,
        status=alert_status,
        severity=severity,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=AlertResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest an alert",
)
def create_alert(
    payload: AlertCreate, request: Request, user: OperatorUser, db: DbSession
) -> AlertResponse:
    return IncidentService(db).create_alert(user, payload, request)


@router.patch("/{alert_id}", response_model=AlertResponse, summary="Update an alert")
def update_alert(
    alert_id: uuid.UUID,
    payload: AlertUpdate,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> AlertResponse:
    return IncidentService(db).update_alert(user, alert_id, payload, request)
