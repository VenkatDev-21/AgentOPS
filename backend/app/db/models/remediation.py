"""Remediation planning, human approval and simulated action execution."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin, utcnow
from app.db.models.enums import (
    ActionStatus,
    ApprovalStatus,
    ExecutionStatus,
    PlanStatus,
    RiskLevel,
)


class RemediationPlan(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "remediation_plans"
    __table_args__ = (Index("ix_remediation_plans_incident", "incident_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=PlanStatus.DRAFT)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default=RiskLevel.MEDIUM)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_agent: Mapped[str] = mapped_column(String(40), nullable=False, default="remediation_planner")
    root_cause_reference: Mapped[str | None] = mapped_column(Text)
    rollback_steps: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    verification_criteria: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    runbook_references: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    estimated_duration_seconds: Mapped[int | None] = mapped_column(Integer)

    actions: Mapped[list[RemediationAction]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="RemediationAction.sequence"
    )
    approvals: Mapped[list[Approval]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )


class RemediationAction(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "remediation_actions"
    __table_args__ = (UniqueConstraint("plan_id", "sequence", name="uq_action_plan_sequence"),)

    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("remediation_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    # Allow-listed action identifier, e.g. "restart_service", "clear_queue".
    action_type: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    parameters: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default=RiskLevel.MEDIUM)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=ActionStatus.PENDING)
    target_service_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL")
    )
    expected_result: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rollback_guidance: Mapped[str | None] = mapped_column(Text)

    plan: Mapped[RemediationPlan] = relationship(back_populates="actions")
    approvals: Mapped[list[Approval]] = relationship(back_populates="action")
    executions: Mapped[list[ActionExecution]] = relationship(back_populates="action")


class Approval(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Human decision record. One approval authorises at most one execution."""

    __tablename__ = "approvals"
    __table_args__ = (
        Index("ix_approvals_org_status", "organization_id", "status"),
        UniqueConstraint("action_id", name="uq_approvals_action"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("remediation_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("remediation_actions.id", ondelete="CASCADE")
    )
    requested_by_agent: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_summary: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    risks: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    expected_result: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rollback_procedure: Mapped[str] = mapped_column(Text, nullable=False, default="")
    required_role: Mapped[str] = mapped_column(String(20), nullable=False, default="engineer")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=ApprovalStatus.PENDING)
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_comment: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    plan: Mapped[RemediationPlan] = relationship(back_populates="approvals")
    action: Mapped[RemediationAction | None] = relationship(back_populates="approvals")


class ActionExecution(Base, UUIDPrimaryKeyMixin):
    """Result of executing one approved action in the simulated environment."""

    __tablename__ = "action_executions"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_action_executions_idempotency"),
    )

    action_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("remediation_actions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("remediation_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="SET NULL")
    )
    executed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=ExecutionStatus.PENDING)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    output: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metrics_before: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    metrics_after: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    action: Mapped[RemediationAction] = relationship(back_populates="executions")
