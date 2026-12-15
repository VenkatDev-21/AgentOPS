"""Read-only queries for the Audit Center.

The audit trail itself is write-only from the application's point of view
(``record_audit``); everything here is a projection for humans and auditors.
Only administrators may read it, because raw audit data contains actor
identities and IP addresses across the whole organization.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.errors import PermissionDeniedError
from app.db.models.identity import User
from app.repositories.audit import AuditRepository, UsageRepository
from app.schemas.audit import (
    AgentUsageBreakdown,
    AuditActionCount,
    AuditEventResponse,
    AuditSummary,
    LLMUsageResponse,
    UsageSummary,
)
from app.schemas.common import Page

_AUDITOR_ROLES = {"admin"}
_TOP_ACTIONS = 8


class AuditQueryService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.audit = AuditRepository(db)
        self.usage = UsageRepository(db)

    # ------------------------------------------------------------------ events
    def list_events(
        self,
        actor: User,
        *,
        query: str | None = None,
        action: str | None = None,
        entity_type: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        time_from: datetime | None = None,
        time_to: datetime | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Page[AuditEventResponse]:
        self._assert_auditor(actor)
        result = self.audit.search(
            organization_id=actor.organization_id,
            query=query,
            action=action,
            entity_type=entity_type,
            actor_user_id=actor_user_id,
            time_from=time_from,
            time_to=time_to,
            page=page,
            page_size=page_size,
        )
        items = [AuditEventResponse.of(event) for event in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def summary(self, actor: User) -> AuditSummary:
        self._assert_auditor(actor)
        counts = self.audit.action_counts(actor.organization_id, limit=_TOP_ACTIONS)
        return AuditSummary(
            total_events=self.audit.total(actor.organization_id),
            top_actions=[
                AuditActionCount(action=action, count=count) for action, count in counts
            ],
            available_actions=self.audit.distinct_actions(actor.organization_id),
        )

    # ------------------------------------------------------------------- usage
    def list_usage(
        self,
        actor: User,
        *,
        agent_run_id: uuid.UUID | None = None,
        agent_name: str | None = None,
        provider: str | None = None,
        success: bool | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Page[LLMUsageResponse]:
        self._assert_auditor(actor)
        result = self.usage.search(
            organization_id=actor.organization_id,
            agent_run_id=agent_run_id,
            agent_name=agent_name,
            provider=provider,
            success=success,
            page=page,
            page_size=page_size,
        )
        items = [LLMUsageResponse.of(record) for record in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def usage_summary(self, actor: User) -> UsageSummary:
        self._assert_auditor(actor)
        totals = self.usage.summary(actor.organization_id)
        breakdown = self.usage.by_agent(actor.organization_id)
        return UsageSummary(
            **totals,
            by_agent=[AgentUsageBreakdown(**row) for row in breakdown],
        )

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _assert_auditor(actor: User) -> None:
        if actor.role_names.isdisjoint(_AUDITOR_ROLES):
            raise PermissionDeniedError(
                "The audit trail is readable by administrators only."
            )


__all__ = ["AuditQueryService"]
