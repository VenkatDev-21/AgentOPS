"""Read-only queries over the append-only audit trail and LLM usage."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import case, func, or_, select

from app.db.models.audit import AuditEvent, LLMUsageRecord
from app.repositories.base import BaseRepository


class AuditRepository(BaseRepository[AuditEvent]):
    model = AuditEvent

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        action: str | None = None,
        entity_type: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        time_from: datetime | None = None,
        time_to: datetime | None = None,
        page: int = 1,
        page_size: int = 50,
    ):
        stmt = select(AuditEvent).where(AuditEvent.organization_id == organization_id)
        if action:
            stmt = stmt.where(AuditEvent.action == action)
        if entity_type:
            stmt = stmt.where(AuditEvent.entity_type == entity_type)
        if actor_user_id is not None:
            stmt = stmt.where(AuditEvent.actor_user_id == actor_user_id)
        if time_from is not None:
            stmt = stmt.where(AuditEvent.created_at >= time_from)
        if time_to is not None:
            stmt = stmt.where(AuditEvent.created_at <= time_to)
        if query:
            term = f"%{query.strip()}%"
            stmt = stmt.where(
                or_(
                    AuditEvent.description.ilike(term),
                    AuditEvent.action.ilike(term),
                    AuditEvent.actor_label.ilike(term),
                )
            )
        stmt = stmt.order_by(AuditEvent.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def action_counts(self, organization_id: uuid.UUID, limit: int = 20) -> list[tuple[str, int]]:
        stmt = (
            select(AuditEvent.action, func.count(AuditEvent.id))
            .where(AuditEvent.organization_id == organization_id)
            .group_by(AuditEvent.action)
            .order_by(func.count(AuditEvent.id).desc())
            .limit(limit)
        )
        return [(row[0], int(row[1])) for row in self.db.execute(stmt).all()]

    def distinct_actions(self, organization_id: uuid.UUID) -> list[str]:
        stmt = (
            select(AuditEvent.action)
            .where(AuditEvent.organization_id == organization_id)
            .distinct()
            .order_by(AuditEvent.action)
        )
        return [row[0] for row in self.db.execute(stmt).all()]

    def total(self, organization_id: uuid.UUID) -> int:
        return self.count(
            select(AuditEvent.id).where(AuditEvent.organization_id == organization_id)
        )


class UsageRepository(BaseRepository[LLMUsageRecord]):
    model = LLMUsageRecord

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        agent_run_id: uuid.UUID | None = None,
        agent_name: str | None = None,
        provider: str | None = None,
        success: bool | None = None,
        page: int = 1,
        page_size: int = 50,
    ):
        stmt = select(LLMUsageRecord).where(
            LLMUsageRecord.organization_id == organization_id
        )
        if agent_run_id is not None:
            stmt = stmt.where(LLMUsageRecord.agent_run_id == agent_run_id)
        if agent_name:
            stmt = stmt.where(LLMUsageRecord.agent_name == agent_name)
        if provider:
            stmt = stmt.where(LLMUsageRecord.provider == provider)
        if success is not None:
            stmt = stmt.where(LLMUsageRecord.success == success)
        stmt = stmt.order_by(LLMUsageRecord.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def summary(self, organization_id: uuid.UUID) -> dict:
        row = self.db.execute(
            select(
                func.count(LLMUsageRecord.id),
                func.coalesce(func.sum(LLMUsageRecord.total_tokens), 0),
                func.coalesce(func.sum(LLMUsageRecord.estimated_cost_usd), 0.0),
                func.coalesce(func.avg(LLMUsageRecord.latency_ms), 0.0),
                func.coalesce(
                    func.sum(case((LLMUsageRecord.success.is_(False), 1), else_=0)), 0
                ),
            ).where(LLMUsageRecord.organization_id == organization_id)
        ).one()
        calls, tokens, cost, latency, failures = row
        return {
            "calls": int(calls or 0),
            "total_tokens": int(tokens or 0),
            "estimated_cost_usd": round(float(cost or 0.0), 6),
            "average_latency_ms": round(float(latency or 0.0), 1),
            "failures": int(failures or 0),
        }

    def by_agent(self, organization_id: uuid.UUID) -> list[dict]:
        stmt = (
            select(
                LLMUsageRecord.agent_name,
                func.count(LLMUsageRecord.id),
                func.coalesce(func.sum(LLMUsageRecord.total_tokens), 0),
                func.coalesce(func.sum(LLMUsageRecord.estimated_cost_usd), 0.0),
            )
            .where(LLMUsageRecord.organization_id == organization_id)
            .group_by(LLMUsageRecord.agent_name)
            .order_by(func.count(LLMUsageRecord.id).desc())
        )
        return [
            {
                "agent_name": row[0] or "unknown",
                "calls": int(row[1]),
                "total_tokens": int(row[2] or 0),
                "estimated_cost_usd": round(float(row[3] or 0.0), 6),
            }
            for row in self.db.execute(stmt).all()
        ]

    def status_groups(
        self,
        organization_id: uuid.UUID,
        *,
        start: datetime | None = None,
        run_ids: list[uuid.UUID] | None = None,
    ) -> list[dict]:
        """Usage rows grouped for accounting-state classification.

        Groups by run/step/agent/model and whether the legacy row has tokens so
        readers can classify rows exactly once without double counting.
        """
        has_tokens = (
            func.coalesce(LLMUsageRecord.prompt_tokens, 0)
            + func.coalesce(LLMUsageRecord.completion_tokens, 0)
            > 0
        )
        stmt = (
            select(
                LLMUsageRecord.agent_run_id,
                LLMUsageRecord.agent_step_id,
                LLMUsageRecord.agent_name,
                LLMUsageRecord.model,
                LLMUsageRecord.usage_status,
                has_tokens.label("has_tokens"),
                func.count(LLMUsageRecord.id),
            )
            .where(LLMUsageRecord.organization_id == organization_id)
            .group_by(
                LLMUsageRecord.agent_run_id,
                LLMUsageRecord.agent_step_id,
                LLMUsageRecord.agent_name,
                LLMUsageRecord.model,
                LLMUsageRecord.usage_status,
                has_tokens,
            )
        )
        if start is not None:
            stmt = stmt.where(LLMUsageRecord.created_at >= start)
        if run_ids is not None:
            if not run_ids:
                return []
            stmt = stmt.where(LLMUsageRecord.agent_run_id.in_(run_ids))
        return [
            {
                "agent_run_id": row[0],
                "agent_step_id": row[1],
                "agent_name": row[2],
                "model": row[3],
                "usage_status": row[4],
                "has_tokens": bool(row[5]),
                "count": int(row[6]),
            }
            for row in self.db.execute(stmt).all()
        ]

    def agent_model_calls(
        self, organization_id: uuid.UUID
    ) -> list[tuple[str | None, str, int]]:
        """Non-empty calls grouped by agent and model, for pricing checks."""
        stmt = (
            select(
                LLMUsageRecord.agent_name,
                LLMUsageRecord.model,
                func.count(LLMUsageRecord.id),
            )
            .where(
                LLMUsageRecord.organization_id == organization_id,
                or_(
                    LLMUsageRecord.prompt_tokens > 0,
                    LLMUsageRecord.completion_tokens > 0,
                ),
            )
            .group_by(LLMUsageRecord.agent_name, LLMUsageRecord.model)
        )
        return [
            (row[0], row[1], int(row[2]))
            for row in self.db.execute(stmt).all()
        ]


__all__ = ["AuditRepository", "UsageRepository"]
