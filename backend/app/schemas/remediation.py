"""Remediation plan, approval and execution schemas."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from app.core.timeutils import ensure_utc, sort_key
from app.db.models.remediation import (
    ActionExecution,
    Approval,
    RemediationAction,
    RemediationPlan,
)


class RemediationActionResponse(BaseModel):
    id: uuid.UUID
    sequence: int
    action_type: str
    title: str
    description: str
    parameters: dict
    risk_level: str
    requires_approval: bool
    status: str
    target_service_id: uuid.UUID | None
    expected_result: str
    rollback_guidance: str | None
    execution_count: int
    last_execution_status: str | None

    @classmethod
    def of(cls, action: RemediationAction) -> RemediationActionResponse:
        executions = sorted(action.executions, key=lambda item: sort_key(item.started_at))
        return cls(
            id=action.id,
            sequence=action.sequence,
            action_type=action.action_type,
            title=action.title,
            description=action.description,
            parameters=action.parameters or {},
            risk_level=action.risk_level,
            requires_approval=action.requires_approval,
            status=action.status,
            target_service_id=action.target_service_id,
            expected_result=action.expected_result,
            rollback_guidance=action.rollback_guidance,
            execution_count=len(executions),
            last_execution_status=executions[-1].status if executions else None,
        )


class ApprovalResponse(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    plan_id: uuid.UUID
    action_id: uuid.UUID | None
    requested_by_agent: str
    reason: str
    evidence_summary: list
    risks: list
    expected_result: str
    rollback_procedure: str
    required_role: str
    status: str
    decided_by_id: uuid.UUID | None
    decided_at: datetime | None
    decision_comment: str | None
    expires_at: datetime | None
    consumed_at: datetime | None
    created_at: datetime

    @classmethod
    def of(cls, approval: Approval) -> ApprovalResponse:
        return cls(
            id=approval.id,
            incident_id=approval.incident_id,
            plan_id=approval.plan_id,
            action_id=approval.action_id,
            requested_by_agent=approval.requested_by_agent,
            reason=approval.reason,
            evidence_summary=list(approval.evidence_summary or []),
            risks=list(approval.risks or []),
            expected_result=approval.expected_result,
            rollback_procedure=approval.rollback_procedure,
            required_role=approval.required_role,
            status=approval.status,
            decided_by_id=approval.decided_by_id,
            decided_at=approval.decided_at,
            decision_comment=approval.decision_comment,
            expires_at=approval.expires_at,
            consumed_at=approval.consumed_at,
            created_at=approval.created_at,
        )


class RemediationPlanResponse(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    agent_run_id: uuid.UUID | None
    title: str
    summary: str
    status: str
    risk_level: str
    requires_approval: bool
    created_by_agent: str
    root_cause_reference: str | None
    rollback_steps: list
    verification_criteria: list
    runbook_references: list
    estimated_duration_seconds: int | None
    created_at: datetime
    updated_at: datetime
    actions: list[RemediationActionResponse]
    approvals: list[ApprovalResponse]

    @classmethod
    def of(cls, plan: RemediationPlan) -> RemediationPlanResponse:
        return cls(
            id=plan.id,
            incident_id=plan.incident_id,
            agent_run_id=plan.agent_run_id,
            title=plan.title,
            summary=plan.summary,
            status=plan.status,
            risk_level=plan.risk_level,
            requires_approval=plan.requires_approval,
            created_by_agent=plan.created_by_agent,
            root_cause_reference=plan.root_cause_reference,
            rollback_steps=list(plan.rollback_steps or []),
            verification_criteria=list(plan.verification_criteria or []),
            runbook_references=list(plan.runbook_references or []),
            estimated_duration_seconds=plan.estimated_duration_seconds,
            created_at=plan.created_at,
            updated_at=plan.updated_at,
            actions=[
                RemediationActionResponse.of(action)
                for action in sorted(plan.actions, key=lambda item: item.sequence)
            ],
            approvals=[
                ApprovalResponse.of(approval)
                for approval in sorted(plan.approvals, key=lambda item: sort_key(item.created_at))
            ],
        )


class ExecutionResponse(BaseModel):
    id: uuid.UUID
    action_id: uuid.UUID
    plan_id: uuid.UUID
    incident_id: uuid.UUID
    approval_id: uuid.UUID | None
    executed_by_id: uuid.UUID | None
    status: str
    started_at: datetime
    completed_at: datetime | None
    duration_ms: int | None
    output: str | None
    result: dict
    error_message: str | None
    is_simulated: bool
    metrics_before: dict
    metrics_after: dict

    @classmethod
    def of(cls, execution: ActionExecution) -> ExecutionResponse:
        return cls(
            id=execution.id,
            action_id=execution.action_id,
            plan_id=execution.plan_id,
            incident_id=execution.incident_id,
            approval_id=execution.approval_id,
            executed_by_id=execution.executed_by_id,
            status=execution.status,
            started_at=execution.started_at,
            completed_at=execution.completed_at,
            duration_ms=execution.duration_ms,
            output=execution.output,
            result=execution.result or {},
            error_message=execution.error_message,
            is_simulated=execution.is_simulated,
            metrics_before=execution.metrics_before or {},
            metrics_after=execution.metrics_after or {},
        )


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approved|rejected|changes_requested)$")
    comment: str | None = Field(default=None, max_length=2000)
    auto_resume: bool = Field(
        default=True,
        description="Resume the paused investigation run once no approvals remain pending",
    )


class ApprovalListItem(ApprovalResponse):
    """Approval plus the context an approver needs before deciding."""

    incident_reference: str | None = None
    incident_title: str | None = None
    incident_severity: str | None = None
    plan_title: str | None = None
    action_title: str | None = None
    action_type: str | None = None
    is_expired: bool = False

    @classmethod
    def with_context(
        cls,
        approval: Approval,
        *,
        incident_reference: str | None = None,
        incident_title: str | None = None,
        incident_severity: str | None = None,
    ) -> ApprovalListItem:
        base = ApprovalResponse.of(approval)
        return cls(
            **base.model_dump(),
            incident_reference=incident_reference,
            incident_title=incident_title,
            incident_severity=incident_severity,
            plan_title=approval.plan.title if approval.plan is not None else None,
            action_title=approval.action.title if approval.action is not None else None,
            action_type=approval.action.action_type if approval.action is not None else None,
            is_expired=is_expired(approval),
        )


class ApprovalDecisionResponse(BaseModel):
    approval: ApprovalResponse
    plan_status: str | None = None
    pending_approvals: int = 0
    resumed_run_id: uuid.UUID | None = None
    run_status: str | None = None
    resume_error: str | None = None


class RemediationPlanSummary(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    agent_run_id: uuid.UUID | None
    title: str
    status: str
    risk_level: str
    requires_approval: bool
    action_count: int
    pending_approvals: int
    estimated_duration_seconds: int | None
    created_at: datetime

    @classmethod
    def of(cls, plan: RemediationPlan) -> RemediationPlanSummary:
        return cls(
            id=plan.id,
            incident_id=plan.incident_id,
            agent_run_id=plan.agent_run_id,
            title=plan.title,
            status=plan.status,
            risk_level=plan.risk_level,
            requires_approval=plan.requires_approval,
            action_count=len(plan.actions),
            pending_approvals=sum(
                1 for approval in plan.approvals if approval.status == "pending"
            ),
            estimated_duration_seconds=plan.estimated_duration_seconds,
            created_at=plan.created_at,
        )


class ActionCatalogItem(BaseModel):
    action_type: str
    label: str
    description: str
    risk_level: str
    requires_approval: bool
    parameters: list[str]


class ActionCatalogResponse(BaseModel):
    simulated: bool = True
    actions: list[ActionCatalogItem]


class ApprovalQueueSummary(BaseModel):
    pending: int
    overdue: int


def is_expired(approval: Approval) -> bool:
    """Expiry check that tolerates naive datetimes from SQLite."""
    if approval.status != "pending" or approval.expires_at is None:
        return False
    expires = ensure_utc(approval.expires_at)
    return expires is not None and expires < datetime.now(UTC)


__all__ = [
    "ActionCatalogItem",
    "ActionCatalogResponse",
    "ApprovalDecisionRequest",
    "ApprovalDecisionResponse",
    "ApprovalListItem",
    "ApprovalQueueSummary",
    "ApprovalResponse",
    "ExecutionResponse",
    "RemediationActionResponse",
    "RemediationPlanResponse",
    "RemediationPlanSummary",
    "is_expired",
]
