"""Agent run, step and evidence schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.db.models.agent import AgentRun, AgentStep, EvidenceItem


class EvidenceResponse(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    description: str
    source_type: str
    source_id: uuid.UUID | None
    source_ref: dict
    relevance: float
    observed_at: datetime | None
    sequence: int

    @classmethod
    def of(cls, item: EvidenceItem) -> EvidenceResponse:
        return cls(
            id=item.id,
            kind=item.kind,
            title=item.title,
            description=item.description,
            source_type=item.source_type,
            source_id=item.source_id,
            source_ref=item.source_ref or {},
            relevance=item.relevance,
            observed_at=item.observed_at,
            sequence=item.sequence,
        )


class AgentStepResponse(BaseModel):
    id: uuid.UUID
    sequence: int
    agent_name: str
    status: str
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    input_summary: str
    output: dict
    evidence_ids: list[str]
    tools_used: list[str]
    tokens_used: int
    model: str | None
    retry_count: int
    error_message: str | None

    @classmethod
    def of(cls, step: AgentStep) -> AgentStepResponse:
        return cls(
            id=step.id,
            sequence=step.sequence,
            agent_name=step.agent_name,
            status=step.status,
            started_at=step.started_at,
            completed_at=step.completed_at,
            duration_ms=step.duration_ms,
            input_summary=step.input_summary,
            output=step.output or {},
            evidence_ids=list(step.evidence_ids or []),
            tools_used=list(step.tools_used or []),
            tokens_used=step.tokens_used,
            model=step.model,
            retry_count=step.retry_count,
            error_message=step.error_message,
        )


class AgentRunListItem(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    status: str
    current_agent: str | None
    verification_outcome: str | None
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    llm_provider: str | None
    total_tokens: int
    estimated_cost_usd: float
    created_at: datetime

    @classmethod
    def of(cls, run: AgentRun) -> AgentRunListItem:
        return cls(
            id=run.id,
            incident_id=run.incident_id,
            status=run.status,
            current_agent=run.current_agent,
            verification_outcome=run.verification_outcome,
            started_at=run.started_at,
            completed_at=run.completed_at,
            duration_ms=run.duration_ms,
            llm_provider=run.llm_provider,
            total_tokens=run.total_prompt_tokens + run.total_completion_tokens,
            estimated_cost_usd=run.estimated_cost_usd,
            created_at=run.created_at,
        )


class AgentRunResponse(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    status: str
    current_agent: str | None
    workflow_version: str
    scope: dict
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    resume_count: int
    verification_outcome: str | None
    error_message: str | None
    llm_provider: str | None
    total_prompt_tokens: int
    total_completion_tokens: int
    estimated_cost_usd: float
    plan_id: uuid.UUID | None = None
    report_id: uuid.UUID | None = None
    steps: list[AgentStepResponse]
    evidence: list[EvidenceResponse]

    @classmethod
    def of(
        cls,
        run: AgentRun,
        *,
        plan_id: uuid.UUID | None = None,
        report_id: uuid.UUID | None = None,
    ) -> AgentRunResponse:
        return cls(
            id=run.id,
            incident_id=run.incident_id,
            status=run.status,
            current_agent=run.current_agent,
            workflow_version=run.workflow_version,
            scope=run.scope or {},
            started_at=run.started_at,
            completed_at=run.completed_at,
            duration_ms=run.duration_ms,
            resume_count=run.resume_count,
            verification_outcome=run.verification_outcome,
            error_message=run.error_message,
            llm_provider=run.llm_provider,
            total_prompt_tokens=run.total_prompt_tokens,
            total_completion_tokens=run.total_completion_tokens,
            estimated_cost_usd=run.estimated_cost_usd,
            plan_id=plan_id,
            report_id=report_id,
            steps=[AgentStepResponse.of(step) for step in sorted(run.steps, key=lambda s: s.sequence)],
            evidence=[
                EvidenceResponse.of(item)
                for item in sorted(run.evidence, key=lambda e: e.sequence)
            ],
        )


class StartInvestigationRequest(BaseModel):
    incident_id: uuid.UUID
    focus: str | None = Field(
        default=None,
        max_length=500,
        description="Optional operator hint describing what to focus on",
    )
    auto_resolve: bool = Field(
        default=True,
        description="Resolve the incident automatically when simulated verification recovers",
    )
    include_runbooks: bool = True


class AgentInfo(BaseModel):
    name: str
    title: str
    order: int
    description: str


class AgentCatalogResponse(BaseModel):
    agents: list[AgentInfo]
    provider: dict[str, Any]


__all__ = [
    "AgentCatalogResponse",
    "AgentInfo",
    "AgentRunListItem",
    "AgentRunResponse",
    "AgentStepResponse",
    "EvidenceResponse",
    "StartInvestigationRequest",
]
