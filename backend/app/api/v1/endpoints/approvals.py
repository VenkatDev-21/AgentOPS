"""Human Approval Center endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import CurrentUser, DbSession, OperatorUser
from app.schemas.common import Page
from app.schemas.remediation import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalListItem,
    ApprovalQueueSummary,
)
from app.services.approval_service import ApprovalService

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get(
    "/queue",
    response_model=ApprovalQueueSummary,
    summary="Pending and overdue approval counts",
)
def queue_summary(user: CurrentUser, db: DbSession) -> ApprovalQueueSummary:
    return ApprovalService(db).queue_summary(user)


@router.get("", response_model=Page[ApprovalListItem], summary="List approval requests")
def list_approvals(
    user: CurrentUser,
    db: DbSession,
    approval_status: Annotated[str | None, Query(alias="status")] = None,
    incident_id: uuid.UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> Page[ApprovalListItem]:
    return ApprovalService(db).list_approvals(
        user,
        status=approval_status,
        incident_id=incident_id,
        page=page,
        page_size=page_size,
    )


@router.get("/{approval_id}", response_model=ApprovalListItem, summary="Inspect one approval")
def get_approval(user: CurrentUser, db: DbSession, approval_id: uuid.UUID) -> ApprovalListItem:
    return ApprovalService(db).get_approval(user, approval_id)


@router.post(
    "/{approval_id}/decide",
    response_model=ApprovalDecisionResponse,
    summary="Approve, reject or request changes (engineers and admins)",
)
def decide(
    request: Request,
    user: OperatorUser,
    db: DbSession,
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
) -> ApprovalDecisionResponse:
    return ApprovalService(db).decide(user, approval_id, payload, request=request)
