"""Agent execution models: runs, steps and collected evidence."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin, utcnow
from app.db.models.enums import AgentRunStatus, StepStatus


class AgentRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One end-to-end investigation workflow for an incident."""

    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_incident_created", "incident_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=AgentRunStatus.PENDING)
    current_agent: Mapped[str | None] = mapped_column(String(40))
    workflow_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    initiated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    # Investigation scope chosen by the operator before starting.
    scope: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    # Serialised workflow checkpoint so an interrupted run can resume.
    checkpoint: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    resume_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    verification_outcome: Mapped[str | None] = mapped_column(String(24))
    error_message: Mapped[str | None] = mapped_column(Text)
    llm_provider: Mapped[str | None] = mapped_column(String(40))
    total_prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    steps: Mapped[list[AgentStep]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="AgentStep.sequence",
        passive_deletes=True,
    )
    evidence: Mapped[list[EvidenceItem]] = relationship(
        back_populates="run", cascade="all, delete-orphan", passive_deletes=True
    )


class AgentStep(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "agent_steps"
    __table_args__ = (UniqueConstraint("agent_run_id", "sequence", name="uq_agent_step_sequence"),)

    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=StepStatus.PENDING)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    input_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    output: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    evidence_ids: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    tools_used: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    model: Mapped[str | None] = mapped_column(String(80))
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)

    run: Mapped[AgentRun] = relationship(back_populates="steps")


class EvidenceItem(Base, UUIDPrimaryKeyMixin):
    """A traceable fact used by an agent.

    Every item points back to the record that produced it (log event, alert,
    runbook chunk, health check, ...) so that a reviewer can verify the claim.
    """

    __tablename__ = "evidence_items"
    __table_args__ = (
        UniqueConstraint("agent_run_id", "dedupe_key", name="uq_evidence_run_dedupe"),
    )

    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_steps.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_id: Mapped[uuid.UUID | None] = mapped_column()
    source_ref: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    relevance: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dedupe_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    run: Mapped[AgentRun] = relationship(back_populates="evidence")
