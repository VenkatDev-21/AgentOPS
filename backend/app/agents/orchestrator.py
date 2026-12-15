"""LangGraph orchestrator for the seven-agent investigation workflow.

Graph shape::

    intake → investigation → root_cause → remediation_planner → approval_gate
                                                     │
                          ┌──────────────────────────┴───────────┐
                     (pending approvals)                 (approved / not required)
                          │                                      │
                         END                              action → verification → reporting → END

Why a graph instead of a chain: the approval gate is a real pause point. The
run stops with ``waiting_approval`` and resumes later from the persisted
checkpoint. Nodes are idempotent and skip themselves when already completed, so
a resume never repeats model calls or duplicates evidence.

The checkpoint is the serialised workflow state stored on ``agent_runs``. It is
deliberately simple and inspectable; LangGraph's own checkpointer can replace
it without changing the node code.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import AGENT_REGISTRY
from app.agents.base import AgentContext, AgentOutcome, EvidenceDraft
from app.agents.tools import Toolbox
from app.core.logging import get_logger
from app.core.timeutils import ensure_utc, utcnow
from app.db.models.agent import AgentRun, AgentStep, EvidenceItem
from app.db.models.audit import LLMUsageRecord
from app.db.models.enums import (
    ActionStatus,
    AgentName,
    AgentRunStatus,
    ApprovalStatus,
    IncidentStatus,
    PlanStatus,
    ReportStatus,
    StepStatus,
    VerificationOutcome,
)
from app.db.models.identity import User
from app.db.models.incident import Incident
from app.db.models.remediation import Approval, RemediationAction, RemediationPlan
from app.db.models.report import IncidentReport
from app.llm.client import LLMClient
from app.llm.factory import get_provider
from app.repositories.incidents import IncidentRepository
from app.services.incident_service import IncidentService

logger = get_logger(__name__)

_AGENT_SEQUENCE = (
    "intake",
    "investigation",
    "root_cause",
    "remediation_planner",
)
_MAX_EVIDENCE_PER_RUN = 120


class WorkflowState(TypedDict, total=False):
    run_id: str
    incident_id: str
    completed: list[str]
    state: dict[str, Any]
    plan_id: str | None
    report_id: str | None
    awaiting_approval: bool
    no_approvals: bool
    error: str | None


class WorkflowCancelled(RuntimeError):
    pass


class Orchestrator:
    def __init__(self, db: Session, *, incident: Incident, run: AgentRun, actor: User) -> None:
        self.db = db
        self.incident = incident
        self.run = run
        self.actor = actor
        self.incidents = IncidentRepository(db)
        self.tools = Toolbox(db, incident=incident, actor=actor)
        self.incident_service = IncidentService(db)
        self._dedupe_keys = {
            key
            for (key,) in db.execute(
                select(EvidenceItem.dedupe_key).where(EvidenceItem.agent_run_id == run.id)
            )
        }

    # ------------------------------------------------------------------ public
    def execute(self) -> AgentRun:
        state = self._load_state()
        graph = self._build_graph()
        try:
            final = graph.invoke(state, config={"recursion_limit": 50})
        except WorkflowCancelled:
            self.run.status = AgentRunStatus.CANCELLED
            self.run.completed_at = utcnow()
            self._flush()
            return self.run
        except Exception as exc:  # noqa: BLE001 - surfaced as a failed run
            logger.exception("workflow_failed", extra={"ctx": {"run_id": str(self.run.id)}})
            self.run.status = AgentRunStatus.FAILED
            self.run.error_message = str(exc)[:2000]
            self.run.completed_at = utcnow()
            self._flush()
            raise
        self._checkpoint(final)
        return self.run

    # ------------------------------------------------------------------- graph
    def _build_graph(self):
        graph = StateGraph(WorkflowState)
        for name in _AGENT_SEQUENCE:
            graph.add_node(name, self._agent_node(name))
        graph.add_node("approval_gate", self._approval_gate)
        graph.add_node("action", self._agent_node("action"))
        graph.add_node("verification", self._agent_node("verification"))
        graph.add_node("reporting", self._agent_node("reporting"))
        graph.add_node("finalize", self._finalize)

        graph.set_entry_point("intake")
        graph.add_edge("intake", "investigation")
        graph.add_edge("investigation", "root_cause")
        graph.add_edge("root_cause", "remediation_planner")
        graph.add_edge("remediation_planner", "approval_gate")
        graph.add_conditional_edges(
            "approval_gate",
            self._route_after_gate,
            {"execute": "action", "skip": "verification", "wait": END},
        )
        graph.add_edge("action", "verification")
        graph.add_edge("verification", "reporting")
        graph.add_edge("reporting", "finalize")
        graph.add_edge("finalize", END)
        return graph.compile()

    def _route_after_gate(self, state: WorkflowState) -> str:
        if state.get("awaiting_approval"):
            return "wait"
        if state.get("no_approvals"):
            return "skip"
        return "execute"

    # ------------------------------------------------------------------- nodes
    def _agent_node(self, name: str):
        def node(state: WorkflowState) -> WorkflowState:
            return self._run_agent(name, state)

        return node

    def _run_agent(self, name: str, state: WorkflowState) -> WorkflowState:
        if name in state.get("completed", []):
            return state
        self._guard_cancel()

        agent = AGENT_REGISTRY[name]
        sequence = len(state.get("completed", [])) + 1
        step = AgentStep(
            agent_run_id=self.run.id,
            sequence=sequence,
            agent_name=name,
            status=StepStatus.RUNNING,
            started_at=utcnow(),
            input_summary=f"{agent.title} started",
        )
        self.db.add(step)
        self.db.flush()

        self.run.current_agent = name
        self.run.status = AgentRunStatus.RUNNING
        if name == "action" and str(self.incident.status) == str(IncidentStatus.AWAITING_APPROVAL):
            self.incident_service.advance_from_agent(
                self.actor,
                self.incident.id,
                IncidentStatus.REMEDIATING,
                note="Executing approved remediation actions",
            )
        self._timeline(
            "agent_started",
            f"{agent.title} started",
            actor_type="agent",
            data={"agent": name, "step_id": str(step.id)},
        )
        self._flush()

        started = utcnow()
        ctx = AgentContext(
            db=self.db,
            incident=self.incident,
            run=self.run,
            actor=self.actor,
            tools=self.tools,
            llm=LLMClient(
                self.db,
                organization_id=self.incident.organization_id,
                agent_run_id=self.run.id,
                agent_step_id=step.id,
                agent_name=name,
            ),
            state=state.get("state", {}),
            plan_id=state.get("plan_id"),
        )
        try:
            outcome: AgentOutcome = agent.run(ctx)
        except Exception as exc:  # noqa: BLE001 - recorded and re-raised
            step.status = StepStatus.FAILED
            step.error_message = str(exc)[:2000]
            step.completed_at = utcnow()
            step.duration_ms = int((step.completed_at - started).total_seconds() * 1000)
            self._timeline(
                "agent_failed",
                f"{agent.title} failed: {exc}",
                actor_type="agent",
                data={"agent": name},
            )
            self._flush()
            raise

        # A runtime provider failure degrades this step to its deterministic,
        # evidence-derived payload. Record it so the fallback is never silent:
        # the step output carries llm_degraded, the timeline gets an event and
        # the usage ledger keeps the failed call.
        if outcome.output.get("llm_degraded"):
            logger.warning(
                "agent_degraded",
                extra={"ctx": {"run_id": str(self.run.id), "agent": name}},
            )
            self._timeline(
                "agent_degraded",
                f"{agent.title} could not reach the model; deterministic evidence was used",
                actor_type="agent",
                data={"agent": name},
            )

        evidence_ids = self._persist_evidence(outcome.evidence, step)
        step.status = StepStatus.COMPLETED
        step.completed_at = utcnow()
        step.duration_ms = int((step.completed_at - started).total_seconds() * 1000)
        step.output = self._json_safe(outcome.output)
        step.evidence_ids = [str(item) for item in evidence_ids]
        step.tools_used = ["incident_context", "log_clusters", "service_health", "runbooks"]

        state.setdefault("state", {})[name] = self._json_safe(outcome.output)
        state.setdefault("completed", []).append(name)

        self._apply_stage_effects(name, outcome)
        self._refresh_usage(step)
        self._timeline(
            "agent_completed",
            f"{agent.title}: {outcome.summary}",
            actor_type="agent",
            data={"agent": name, "step_id": str(step.id)},
        )
        self._checkpoint(state)
        return state

    def _apply_stage_effects(self, name: str, outcome: AgentOutcome) -> None:
        if name == "root_cause":
            self.incident.root_cause_summary = str(outcome.output.get("root_cause") or "")[:4000]
            self.incident.root_cause_confidence = float(outcome.output.get("confidence") or 0)
            self._timeline(
                "root_cause_identified",
                f"Root cause: {outcome.output.get('root_cause', '')[:400]}",
                actor_type="agent",
                data={"confidence": self.incident.root_cause_confidence},
            )
        elif name == "verification":
            outcome_value = str(outcome.output.get("outcome") or VerificationOutcome.INCONCLUSIVE)
            self.run.verification_outcome = outcome_value
            # Only advance when remediation actually ran: a rejected plan skips
            # straight from investigating to verification, and the state machine
            # (correctly) forbids investigating -> verifying.
            if str(self.incident.status) in {
                str(IncidentStatus.REMEDIATING),
                str(IncidentStatus.VERIFYING),
            }:
                self.incident_service.advance_from_agent(
                    self.actor,
                    self.incident.id,
                    IncidentStatus.VERIFYING,
                    note=f"Verification outcome: {outcome_value} (simulated)",
                )

    # --------------------------------------------------------- approval gate
    def _approval_gate(self, state: WorkflowState) -> WorkflowState:
        self._guard_cancel()
        state["awaiting_approval"] = False
        state["no_approvals"] = False

        plan_id = state.get("plan_id")
        if plan_id:
            plan = self.db.get(RemediationPlan, uuid.UUID(str(plan_id)))
        else:
            plan = self._persist_plan(state)
            state["plan_id"] = str(plan.id) if plan else None

        if plan is None:
            state["no_approvals"] = True
            self._checkpoint(state)
            return state

        approvals = list(plan.approvals)
        pending = [item for item in approvals if item.status == ApprovalStatus.PENDING]
        approved = [
            item
            for item in approvals
            if item.status == ApprovalStatus.APPROVED and item.consumed_at is None
        ]
        needs_approval = any(action.requires_approval for action in plan.actions)

        if pending:
            state["awaiting_approval"] = True
            self.run.status = AgentRunStatus.WAITING_APPROVAL
            self.run.current_agent = "approval_gate"
            if str(self.incident.status) != str(IncidentStatus.AWAITING_APPROVAL):
                self.incident_service.advance_from_agent(
                    self.actor,
                    self.incident.id,
                    IncidentStatus.AWAITING_APPROVAL,
                    note=f"{len(pending)} action(s) awaiting human approval",
                )
            self._timeline(
                "approval_requested",
                f"{len(pending)} remediation action(s) awaiting approval",
                actor_type="agent",
                data={"plan_id": str(plan.id), "pending": len(pending)},
            )
        elif needs_approval and not approved:
            # Every required approval was rejected or expired.
            plan.status = PlanStatus.REJECTED
            for action in plan.actions:
                if action.status in {ActionStatus.AWAITING_APPROVAL, ActionStatus.PENDING}:
                    action.status = ActionStatus.REJECTED
            state["no_approvals"] = True
            if str(self.incident.status) == str(IncidentStatus.AWAITING_APPROVAL):
                self.incident_service.advance_from_agent(
                    self.actor,
                    self.incident.id,
                    IncidentStatus.INVESTIGATING,
                    note="Remediation plan rejected; returning to investigation",
                )
            self._timeline(
                "plan_rejected",
                "No remediation action was approved",
                actor_type="agent",
                data={"plan_id": str(plan.id)},
            )
        else:
            self.run.status = AgentRunStatus.RUNNING
            self.run.current_agent = "action"

        self._checkpoint(state)
        return state

    def _persist_plan(self, state: WorkflowState) -> RemediationPlan | None:
        plan_output = (state.get("state") or {}).get("remediation_planner") or {}
        actions = plan_output.get("actions") or []
        if not actions:
            return None

        plan = RemediationPlan(
            organization_id=self.incident.organization_id,
            incident_id=self.incident.id,
            agent_run_id=self.run.id,
            title=str(plan_output.get("title") or "Remediation plan")[:255],
            summary=str(plan_output.get("summary") or "")[:4000],
            status=PlanStatus.PENDING_APPROVAL,
            risk_level=str(plan_output.get("risk_level") or "medium"),
            requires_approval=True,
            created_by_agent=str(AgentName.REMEDIATION_PLANNER),
            root_cause_reference=self.incident.root_cause_summary,
            rollback_steps=list(plan_output.get("rollback_steps") or []),
            verification_criteria=list(plan_output.get("verification_criteria") or []),
            runbook_references=list(plan_output.get("runbook_references") or []),
            estimated_duration_seconds=int(plan_output.get("estimated_duration_seconds") or 300),
        )
        self.db.add(plan)
        self.db.flush()

        target_service_id = self.incident.service_id
        evidence_titles = [
            item.title
            for item in self.db.execute(
                select(EvidenceItem).where(EvidenceItem.agent_run_id == self.run.id).limit(6)
            ).scalars()
        ]

        for index, action_payload in enumerate(actions[:4], start=1):
            requires_approval = bool(action_payload.get("requires_approval", True))
            action = RemediationAction(
                plan_id=plan.id,
                sequence=index,
                action_type=str(action_payload.get("action_type")),
                title=str(action_payload.get("title") or "")[:255],
                description=str(action_payload.get("description") or "")[:2000],
                parameters=action_payload.get("parameters") or {},
                risk_level=str(action_payload.get("risk_level") or "medium"),
                requires_approval=requires_approval,
                status=ActionStatus.AWAITING_APPROVAL if requires_approval else ActionStatus.PENDING,
                target_service_id=target_service_id,
                expected_result=str(action_payload.get("expected_result") or "")[:1000],
                rollback_guidance=action_payload.get("rollback_guidance"),
            )
            self.db.add(action)
            self.db.flush()
            if requires_approval:
                approval = Approval(
                    organization_id=self.incident.organization_id,
                    incident_id=self.incident.id,
                    plan_id=plan.id,
                    action_id=action.id,
                    requested_by_agent=str(AgentName.REMEDIATION_PLANNER),
                    reason=plan.summary or plan.title,
                    evidence_summary=evidence_titles,
                    risks=[str(action_payload.get("risk_level") or "medium")],
                    expected_result=action.expected_result,
                    rollback_procedure=str(
                        action_payload.get("rollback_guidance") or "Revert the action manually."
                    ),
                    required_role="engineer",
                    status=ApprovalStatus.PENDING,
                    expires_at=utcnow() + timedelta(hours=24),
                )
                self.db.add(approval)
                # Keep the in-session collections consistent: the action agent
                # reads ``action.approvals`` right after the gate, before any
                # reload from the database.
                action.approvals.append(approval)
                plan.approvals.append(approval)

        self._timeline(
            "plan_created",
            f"Remediation plan '{plan.title}' created with {len(plan.actions)} action(s)",
            actor_type="agent",
            data={"plan_id": str(plan.id)},
        )
        self._flush()
        return plan

    # --------------------------------------------------------------- finalize
    def _finalize(self, state: WorkflowState) -> WorkflowState:
        verification = (state.get("state") or {}).get("verification") or {}
        outcome = str(verification.get("outcome") or VerificationOutcome.INCONCLUSIVE)
        report_id = self._persist_report(state)

        self.run.status = AgentRunStatus.COMPLETED
        self.run.current_agent = None
        self.run.completed_at = utcnow()
        started_at = ensure_utc(self.run.started_at)
        completed_at = ensure_utc(self.run.completed_at)
        if started_at is not None and completed_at is not None:
            self.run.duration_ms = int((completed_at - started_at).total_seconds() * 1000)
        self.run.verification_outcome = outcome

        if (
            outcome == VerificationOutcome.RECOVERED
            and self.run.scope.get("auto_resolve", True)
            and str(self.incident.status) == str(IncidentStatus.VERIFYING)
        ):
            self.incident_service.advance_from_agent(
                self.actor,
                self.incident.id,
                IncidentStatus.RESOLVED,
                note="Auto-resolved after successful simulated verification",
            )

        self._timeline(
            "run_completed",
            f"Investigation run completed ({outcome}); report {report_id or 'not generated'}",
            actor_type="agent",
            data={"outcome": outcome, "report_id": report_id},
        )
        self._checkpoint(state)
        return state

    def _persist_report(self, state: WorkflowState) -> str | None:
        if state.get("report_id"):
            return str(state["report_id"])
        report_output = (state.get("state") or {}).get("reporting") or {}
        if not report_output.get("content_markdown"):
            return None
        max_version = self.db.execute(
            select(func.coalesce(func.max(IncidentReport.version), 0)).where(
                IncidentReport.incident_id == self.incident.id
            )
        ).scalar_one()
        report = IncidentReport(
            organization_id=self.incident.organization_id,
            incident_id=self.incident.id,
            agent_run_id=self.run.id,
            report_type="post_incident",
            status=ReportStatus.GENERATED,
            title=str(report_output.get("title") or "Post-incident report")[:255],
            summary=str(report_output.get("summary") or "")[:4000],
            content=report_output.get("content") or {},
            content_markdown=str(report_output.get("content_markdown") or ""),
            version=int(max_version or 0) + 1,
            generated_by_agent=str(AgentName.REPORTING),
            generated_by_id=self.actor.id,
        )
        self.db.add(report)
        self.db.flush()
        state["report_id"] = str(report.id)
        self._timeline(
            "report_generated",
            f"Post-incident report v{report.version} generated",
            actor_type="agent",
            data={"report_id": str(report.id)},
        )
        return str(report.id)

    # ---------------------------------------------------------------- helpers
    def _guard_cancel(self) -> None:
        self.db.refresh(self.run)
        if self.run.cancel_requested:
            raise WorkflowCancelled("Run cancellation was requested.")

    def _persist_evidence(self, drafts: list[EvidenceDraft], step: AgentStep) -> list[uuid.UUID]:
        ids: list[uuid.UUID] = []
        for draft in drafts[:20]:
            if len(self._dedupe_keys) >= _MAX_EVIDENCE_PER_RUN:
                break
            key = hashlib.sha256(
                f"{draft.kind}|{draft.title}|{draft.source_id}".encode()
            ).hexdigest()[:120]
            if key in self._dedupe_keys:
                continue
            item = EvidenceItem(
                agent_run_id=self.run.id,
                incident_id=self.incident.id,
                step_id=step.id,
                kind=draft.kind[:40],
                title=draft.title[:255],
                description=draft.description[:4000],
                source_type=draft.source_type[:40],
                source_id=draft.source_id,
                source_ref=draft.source_ref,
                observed_at=draft.observed_at,
                relevance=min(max(float(draft.relevance), 0.0), 1.0),
                sequence=len(self._dedupe_keys),
                dedupe_key=key,
            )
            self.db.add(item)
            self.db.flush()
            self._dedupe_keys.add(key)
            ids.append(item.id)
        return ids

    def _refresh_usage(self, step: AgentStep) -> None:
        prompt_tokens, completion_tokens, cost = self.db.execute(
            select(
                func.coalesce(func.sum(LLMUsageRecord.prompt_tokens), 0),
                func.coalesce(func.sum(LLMUsageRecord.completion_tokens), 0),
                func.coalesce(func.sum(LLMUsageRecord.estimated_cost_usd), 0.0),
            ).where(LLMUsageRecord.agent_run_id == self.run.id)
        ).one()
        self.run.total_prompt_tokens = int(prompt_tokens or 0)
        self.run.total_completion_tokens = int(completion_tokens or 0)
        self.run.estimated_cost_usd = round(float(cost or 0.0), 6)
        self.run.llm_provider = get_provider().name
        step.tokens_used = int(prompt_tokens or 0) + int(completion_tokens or 0)
        step.model = get_provider().model

    def _timeline(
        self,
        event_type: str,
        message: str,
        *,
        actor_type: str = "agent",
        data: dict | None = None,
    ) -> None:
        self.incidents.add_timeline_event(
            self.incident,
            event_type=event_type,
            message=message[:2000],
            actor_type=actor_type,
            actor_id=self.actor.id if actor_type == "user" else None,
            data=data or {},
        )

    def _checkpoint(self, state: WorkflowState) -> None:
        self.run.checkpoint = {
            "state": self._json_safe(state.get("state", {})),
            "completed": list(state.get("completed", [])),
            "plan_id": state.get("plan_id"),
            "report_id": state.get("report_id"),
            "updated_at": utcnow().isoformat(),
        }
        self._flush()

    def _load_state(self) -> WorkflowState:
        checkpoint = self.run.checkpoint or {}
        state: WorkflowState = {
            "run_id": str(self.run.id),
            "incident_id": str(self.incident.id),
            "completed": list(checkpoint.get("completed") or []),
            "state": dict(checkpoint.get("state") or {}),
            "plan_id": checkpoint.get("plan_id"),
            "report_id": checkpoint.get("report_id"),
            "awaiting_approval": False,
            "no_approvals": False,
            "error": None,
        }
        return state

    def _flush(self) -> None:
        self.db.flush()

    @staticmethod
    def _json_safe(value: Any) -> Any:
        return json.loads(json.dumps(value, default=str))


__all__ = ["Orchestrator", "WorkflowCancelled", "WorkflowState"]
