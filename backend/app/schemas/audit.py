"""Audit trail and LLM usage schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.db.models.audit import AuditEvent, LLMUsageRecord
from app.llm.client import persisted_usage_status


class AuditEventResponse(BaseModel):
    id: uuid.UUID
    actor_type: str
    actor_user_id: uuid.UUID | None
    actor_label: str
    action: str
    entity_type: str
    entity_id: str | None
    description: str
    ip_address: str | None
    request_id: str | None
    data: dict
    created_at: datetime

    @classmethod
    def of(cls, event: AuditEvent) -> AuditEventResponse:
        return cls(
            id=event.id,
            actor_type=event.actor_type,
            actor_user_id=event.actor_user_id,
            actor_label=event.actor_label,
            action=event.action,
            entity_type=event.entity_type,
            entity_id=event.entity_id,
            description=event.description,
            ip_address=event.ip_address,
            request_id=event.request_id,
            data=event.data or {},
            created_at=event.created_at,
        )


class AuditActionCount(BaseModel):
    action: str
    count: int


class AuditSummary(BaseModel):
    total_events: int
    top_actions: list[AuditActionCount]
    available_actions: list[str]


class LLMUsageResponse(BaseModel):
    id: uuid.UUID
    agent_run_id: uuid.UUID | None
    agent_name: str | None
    provider: str
    model: str
    operation: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: int
    estimated_cost_usd: float
    pricing_status: str
    success: bool
    error_message: str | None
    created_at: datetime

    @classmethod
    def of(cls, record: LLMUsageRecord) -> LLMUsageResponse:
        return cls(
            id=record.id,
            agent_run_id=record.agent_run_id,
            agent_name=record.agent_name,
            provider=record.provider,
            model=record.model,
            operation=record.operation,
            prompt_tokens=record.prompt_tokens,
            completion_tokens=record.completion_tokens,
            total_tokens=record.total_tokens,
            latency_ms=record.latency_ms,
            estimated_cost_usd=record.estimated_cost_usd,
            pricing_status=persisted_usage_status(
                record.model,
                record.prompt_tokens,
                record.completion_tokens,
                record.usage_status,
            ),
            success=record.success,
            error_message=record.error_message,
            created_at=record.created_at,
        )


class AgentUsageBreakdown(BaseModel):
    agent_name: str
    calls: int
    total_tokens: int
    estimated_cost_usd: float
    unpriced_calls: int = 0
    priced_calls: int = 0
    zero_usage_calls: int = 0
    usage_unknown_calls: int = 0
    # True only when every call is priced or provider-confirmed zero usage.
    cost_complete: bool = True


class UsageSummary(BaseModel):
    calls: int
    total_tokens: int
    estimated_cost_usd: float
    average_latency_ms: float
    failures: int
    unpriced_calls: int = 0
    priced_calls: int = 0
    zero_usage_calls: int = 0
    usage_unknown_calls: int = 0
    # ``estimated_cost_usd`` is a known subtotal; unknown/unpriced calls are not
    # silently counted as free, so include this flag alongside any total.
    cost_complete: bool = True
    by_agent: list[AgentUsageBreakdown]


__all__ = [
    "AgentUsageBreakdown",
    "AuditActionCount",
    "AuditEventResponse",
    "AuditSummary",
    "LLMUsageResponse",
    "UsageSummary",
]
