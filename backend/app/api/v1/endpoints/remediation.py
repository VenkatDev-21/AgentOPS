"""Remediation plan and simulated execution endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import CurrentUser, DbSession, OperatorUser
from app.schemas.common import Page
from app.schemas.remediation import (
    ActionCatalogResponse,
    ExecutionResponse,
    RemediationPlanResponse,
    RemediationPlanSummary,
)
from app.services.remediation_service import RemediationService

router = APIRouter(prefix="/remediation", tags=["remediation"])


@router.get(
    "/catalog",
    response_model=ActionCatalogResponse,
    summary="Allow-listed action types available to the planner",
)
def get_catalog(user: CurrentUser, db: DbSession) -> ActionCatalogResponse:
    return RemediationService(db).catalog()


@router.get("/plans", response_model=Page[RemediationPlanSummary], summary="List remediation plans")
def list_plans(
    user: CurrentUser,
    db: DbSession,
    incident_id: uuid.UUID | None = None,
    plan_status: Annotated[str | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> Page[RemediationPlanSummary]:
    return RemediationService(db).list_plans(
        user,
        incident_id=incident_id,
        status=plan_status,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/plans/{plan_id}",
    response_model=RemediationPlanResponse,
    summary="Inspect a plan with actions, approvals and execution history",
)
def get_plan(user: CurrentUser, db: DbSession, plan_id: uuid.UUID) -> RemediationPlanResponse:
    return RemediationService(db).get_plan(user, plan_id)


@router.post(
    "/plans/{plan_id}/actions/{action_id}/execute",
    response_model=ExecutionResponse,
    summary="Execute one approved action in the simulated environment",
)
def execute_action(
    request: Request,
    user: OperatorUser,
    db: DbSession,
    plan_id: uuid.UUID,
    action_id: uuid.UUID,
) -> ExecutionResponse:
    return RemediationService(db).execute(user, plan_id, action_id, request=request)


@router.post(
    "/plans/{plan_id}/cancel",
    response_model=RemediationPlanResponse,
    summary="Cancel a plan and reject its pending approvals",
)
def cancel_plan(
    request: Request, user: OperatorUser, db: DbSession, plan_id: uuid.UUID
) -> RemediationPlanResponse:
    return RemediationService(db).cancel_plan(user, plan_id, request=request)


@router.get(
    "/executions",
    response_model=Page[ExecutionResponse],
    summary="List simulated action executions",
)
def list_executions(
    user: CurrentUser,
    db: DbSession,
    incident_id: uuid.UUID | None = None,
    plan_id: uuid.UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[ExecutionResponse]:
    return RemediationService(db).list_executions(
        user,
        incident_id=incident_id,
        plan_id=plan_id,
        page=page,
        page_size=page_size,
    )
