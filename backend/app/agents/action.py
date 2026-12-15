"""Action agent: execute approved actions in the simulated environment."""

from __future__ import annotations

import uuid

from app.agents.base import Agent, AgentContext, AgentOutcome, EvidenceDraft
from app.db.models.enums import ActionStatus, ApprovalStatus
from app.db.models.remediation import RemediationPlan
from app.services.simulation import execute_action


class ActionAgent(Agent):
    name = "action"
    title = "Action Agent"

    def run(self, ctx: AgentContext) -> AgentOutcome:
        plan_id = ctx.plan_id or (ctx.run.checkpoint or {}).get("plan_id")
        if not plan_id:
            return AgentOutcome(
                summary="No remediation plan available",
                output={"executions": [], "skipped": "missing_plan"},
            )

        plan = ctx.db.get(RemediationPlan, uuid.UUID(str(plan_id)))
        if plan is None:
            return AgentOutcome(
                summary="Remediation plan not found",
                output={"executions": [], "skipped": "plan_not_found"},
            )

        executed: list[dict] = []
        skipped: list[dict] = []
        evidence: list[EvidenceDraft] = []

        for action in sorted(plan.actions, key=lambda item: item.sequence):
            approval = next(
                (
                    item
                    for item in action.approvals
                    if item.status == ApprovalStatus.APPROVED and item.consumed_at is None
                ),
                None,
            )
            if action.requires_approval and approval is None:
                skipped.append(
                    {
                        "action_id": str(action.id),
                        "title": action.title,
                        "reason": "awaiting_approval",
                    }
                )
                continue
            if action.status in {ActionStatus.SUCCEEDED, ActionStatus.FAILED}:
                skipped.append(
                    {
                        "action_id": str(action.id),
                        "title": action.title,
                        "reason": "already_executed",
                    }
                )
                continue

            execution = execute_action(ctx.db, action, actor=ctx.actor, approval=approval, plan=plan)
            executed.append(
                {
                    "action_id": str(action.id),
                    "execution_id": str(execution.id),
                    "title": action.title,
                    "action_type": action.action_type,
                    "status": str(execution.status),
                    "duration_ms": execution.duration_ms,
                    "metrics_before": execution.metrics_before,
                    "metrics_after": execution.metrics_after,
                    "is_simulated": True,
                }
            )
            evidence.append(
                EvidenceDraft(
                    kind="execution",
                    title=f"{action.title}: {execution.status}",
                    description=execution.output or "",
                    source_type="action_execution",
                    source_id=execution.id,
                    source_ref={"action_type": action.action_type, "simulated": True},
                    relevance=0.9,
                )
            )

        return AgentOutcome(
            summary=f"Executed {len(executed)} action(s) in simulation, {len(skipped)} skipped",
            output={
                "executions": executed,
                "skipped": skipped,
                "plan_status": str(plan.status),
                "simulated": True,
            },
            evidence=evidence,
        )
