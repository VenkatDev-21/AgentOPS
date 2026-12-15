"""Audit Center endpoints: audit trail and LLM usage (administrators only)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import AdminUser, DbSession
from app.schemas.audit import AuditEventResponse, AuditSummary, LLMUsageResponse, UsageSummary
from app.schemas.common import Page
from app.services.audit_query_service import AuditQueryService

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=Page[AuditEventResponse], summary="Search the audit trail")
def list_audit_events(
    user: AdminUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=160)] = None,
    action: Annotated[str | None, Query(max_length=80)] = None,
    entity_type: Annotated[str | None, Query(max_length=40)] = None,
    actor_user_id: uuid.UUID | None = None,
    time_from: datetime | None = None,
    time_to: datetime | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[AuditEventResponse]:
    return AuditQueryService(db).list_events(
        user,
        query=q,
        action=action,
        entity_type=entity_type,
        actor_user_id=actor_user_id,
        time_from=time_from,
        time_to=time_to,
        page=page,
        page_size=page_size,
    )


@router.get("/summary", response_model=AuditSummary, summary="Audit volume and top actions")
def get_audit_summary(user: AdminUser, db: DbSession) -> AuditSummary:
    return AuditQueryService(db).summary(user)


@router.get(
    "/usage",
    response_model=Page[LLMUsageResponse],
    summary="Model invocations with tokens, latency and cost",
)
def list_llm_usage(
    user: AdminUser,
    db: DbSession,
    agent_run_id: uuid.UUID | None = None,
    agent_name: Annotated[str | None, Query(max_length=40)] = None,
    provider: Annotated[str | None, Query(max_length=40)] = None,
    success: bool | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[LLMUsageResponse]:
    return AuditQueryService(db).list_usage(
        user,
        agent_run_id=agent_run_id,
        agent_name=agent_name,
        provider=provider,
        success=success,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/usage/summary",
    response_model=UsageSummary,
    summary="Aggregate token usage, cost and failures per agent",
)
def get_usage_summary(user: AdminUser, db: DbSession) -> UsageSummary:
    return AuditQueryService(db).usage_summary(user)
