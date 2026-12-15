"""Verification agent: decide whether the incident actually recovered.

In this build the post-action telemetry is simulated, which is stated in every
output. The decision rule is explicit so a reviewer can audit it:

* recovered           — every executed action succeeded and no error cluster remains
* partially_recovered — some actions succeeded, or simulated error rate fell but not to target
* not_recovered       — no action succeeded
* inconclusive        — nothing was executed
"""

from __future__ import annotations

from app.agents.base import Agent, AgentContext, AgentOutcome, EvidenceDraft
from app.db.models.enums import ExecutionStatus, VerificationOutcome


class VerificationAgent(Agent):
    name = "verification"
    title = "Verification Agent"

    def run(self, ctx: AgentContext) -> AgentOutcome:
        action_result = ctx.finding("action")
        executions = action_result.get("executions") or []
        health = ctx.tools.service_health()
        clusters = ctx.tools.log_clusters(limit=5)
        incident = ctx.tools.incident_context().data

        succeeded = [
            item for item in executions if item.get("status") == ExecutionStatus.SUCCEEDED
        ]
        failed = [
            item for item in executions if item.get("status") == ExecutionStatus.FAILED
        ]
        residual_errors = sum(item["count"] for item in clusters.data)

        if not executions:
            outcome = VerificationOutcome.INCONCLUSIVE
        elif failed and not succeeded:
            outcome = VerificationOutcome.NOT_RECOVERED
        elif failed:
            outcome = VerificationOutcome.PARTIALLY_RECOVERED
        elif residual_errors > 25:
            outcome = VerificationOutcome.PARTIALLY_RECOVERED
        else:
            outcome = VerificationOutcome.RECOVERED

        checks = [
            {
                "name": "Actions executed",
                "passed": bool(executions) and not failed,
                "detail": f"{len(succeeded)} succeeded, {len(failed)} failed",
            },
            {
                "name": "Residual error clusters",
                "passed": residual_errors <= 25,
                "detail": f"{residual_errors} residual error/critical events in window",
            },
            {
                "name": "Service health",
                "passed": all(
                    item["status"] in {"operational", "unknown"} for item in health.data
                ),
                "detail": (
                    ", ".join(f"{item['name']}={item['status']}" for item in health.data)
                    or "no services"
                ),
            },
        ]

        delta_error_rate = None
        if executions:
            before = executions[0].get("metrics_before") or {}
            after = executions[0].get("metrics_after") or {}
            if before.get("error_rate") and after.get("error_rate") is not None:
                delta_error_rate = round(
                    (float(after["error_rate"]) - float(before["error_rate"]))
                    / max(float(before["error_rate"]), 1e-6),
                    3,
                )

        mock_payload = {
            "outcome": str(outcome),
            "summary": (
                f"Verification is simulated. {len(succeeded)} action(s) succeeded, "
                f"{len(failed)} failed, {residual_errors} residual error events."
            ),
            "checks": checks,
            "delta_error_rate": delta_error_rate,
            "recommended_next_step": (
                "Resolve the incident and publish the report."
                if outcome == VerificationOutcome.RECOVERED
                else "Re-open investigation and adjust the remediation plan."
            ),
        }

        merged, degraded = self.ask(
            ctx,
            instruction=(
                "Verify remediation outcome. Return JSON with keys: outcome "
                "(recovered|partially_recovered|not_recovered|inconclusive), summary, "
                "checks (list of {name, passed, detail}), delta_error_rate, "
                "recommended_next_step. The environment is simulated."
            ),
            sections=[
                ("incident", str(incident)),
                ("executions", str(executions)),
                ("service_health", str(health.data)),
                ("residual_error_patterns", str(clusters.data)),
            ],
            mock_payload=mock_payload,
        )

        outcome_value = str(merged.get("outcome") or outcome)
        allowed = {str(item) for item in VerificationOutcome}
        if outcome_value not in allowed:
            outcome_value = str(outcome)

        evidence = [
            EvidenceDraft(
                kind="verification",
                title=f"Verification outcome: {outcome_value}",
                description=str(merged.get("summary") or mock_payload["summary"])[:1500],
                source_type="agent",
                source_ref={"simulated": True, "checks": len(checks)},
                relevance=0.9,
            )
        ]

        return AgentOutcome(
            summary=f"Verification {outcome_value}",
            output={
                "outcome": outcome_value,
                "summary": str(merged.get("summary") or mock_payload["summary"])[:2000],
                "checks": merged.get("checks") if isinstance(merged.get("checks"), list) else checks,
                "delta_error_rate": merged.get("delta_error_rate", delta_error_rate),
                "recommended_next_step": str(merged.get("recommended_next_step") or "")[:400],
                "simulated": True,
                "llm_degraded": degraded,
            },
            evidence=evidence,
        )
