"""AI investigation center endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import CurrentUser, DbSession, OperatorUser
from app.schemas.agent import (
    AgentCatalogResponse,
    AgentRunListItem,
    AgentRunResponse,
    StartInvestigationRequest,
)
from app.schemas.common import Page
from app.services.investigation_service import InvestigationService

router = APIRouter(prefix="/investigations", tags=["investigations"])


@router.get(
    "/catalog",
    response_model=AgentCatalogResponse,
    summary="Agent registry and active LLM provider",
)
def get_catalog(user: CurrentUser, db: DbSession) -> AgentCatalogResponse:
    return InvestigationService(db).catalog()


@router.get(
    "",
    response_model=Page[AgentRunListItem],
    summary="List investigation runs",
)
def list_runs(
    user: CurrentUser,
    db: DbSession,
    incident_id: uuid.UUID | None = None,
    run_status: Annotated[str | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> Page[AgentRunListItem]:
    return InvestigationService(db).list_runs(
        user,
        incident_id=incident_id,
        status=run_status,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=AgentRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start the seven-agent investigation workflow",
)
def start_investigation(
    request: Request,
    user: OperatorUser,
    db: DbSession,
    payload: StartInvestigationRequest,
) -> AgentRunResponse:
    return InvestigationService(db).start(user, payload, request=request)


@router.get("/{run_id}", response_model=AgentRunResponse, summary="Inspect a run in detail")
def get_run(user: CurrentUser, db: DbSession, run_id: uuid.UUID) -> AgentRunResponse:
    return InvestigationService(db).get_run(user, run_id)


@router.post(
    "/{run_id}/resume",
    response_model=AgentRunResponse,
    summary="Resume a run after human approval decisions",
)
def resume_run(
    request: Request, user: OperatorUser, db: DbSession, run_id: uuid.UUID
) -> AgentRunResponse:
    return InvestigationService(db).resume(user, run_id, request=request)


@router.post(
    "/{run_id}/cancel",
    response_model=AgentRunResponse,
    summary="Cancel a pending or waiting run",
)
def cancel_run(
    request: Request, user: OperatorUser, db: DbSession, run_id: uuid.UUID
) -> AgentRunResponse:
    return InvestigationService(db).cancel(user, run_id, request=request)
