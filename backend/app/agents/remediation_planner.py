"""Remediation planner: turn a root cause into allow-listed, approved actions."""

from __future__ import annotations

from app.agents.base import Agent, AgentContext, AgentOutcome, EvidenceDraft, clamp_confidence
from app.services.simulation import action_catalog_payload, sanitize_action

_CONNECTION_WORDS = ("connection", "pool", "timeout", "timed out", "socket", "upstream")
_DEPLOY_WORDS = ("deploy", "release", "rollback", "regression", "version", "canary", "migration")
_LOAD_WORDS = ("cpu", "memory", "saturation", "load", "queue", "backlog", "replica")
_CACHE_WORDS = ("cache", "stale", "invalidat")
_FLAG_WORDS = ("feature", "flag", "config")


def _choose_actions(text: str, service_name: str) -> list[dict]:
    lowered = text.lower()
    actions: list[dict] = []

    def add(action_type: str, title: str, parameters: dict, *, expected: str, risk: str, rollback: str):
        if any(item["action_type"] == action_type for item in actions):
            return
        actions.append(
            {
                "action_type": action_type,
                "title": title,
                "parameters": {"service": service_name, **parameters},
                "expected_result": expected,
                "risk_level": risk,
                "requires_approval": True,
                "rollback_guidance": rollback,
            }
        )

    if any(word in lowered for word in _CONNECTION_WORDS):
        add(
            "drain_connection_pool",
            "Drain the connection pool",
            {"pool": "primary"},
            expected="Pool returns to below 70% utilisation and timeouts stop.",
            risk="low",
            rollback="Pools refill automatically; no rollback required.",
        )
    if any(word in lowered for word in _DEPLOY_WORDS):
        add(
            "rollback_deployment",
            "Roll back the latest deployment",
            {"target_version": "previous"},
            expected="Error rate returns to the pre-deployment baseline.",
            risk="high",
            rollback="Re-deploy the current version if the rollback does not improve error rate.",
        )
    if any(word in lowered for word in _LOAD_WORDS):
        add(
            "scale_replicas",
            "Scale out by two replicas",
            {"replicas": "+2"},
            expected="p99 latency and queue depth fall within SLO.",
            risk="medium",
            rollback="Scale back to the previous replica count.",
        )
    if any(word in lowered for word in _CACHE_WORDS):
        add(
            "clear_cache",
            "Clear and warm the service cache",
            {"cache": "primary"},
            expected="Stale responses disappear and error rate falls.",
            risk="low",
            rollback="Cache warms from the primary store automatically.",
        )
    if any(word in lowered for word in _FLAG_WORDS):
        add(
            "toggle_feature_flag",
            "Disable the suspect feature flag",
            {"flag": "suspect_path", "state": "off"},
            expected="Traffic stops reaching the faulty code path.",
            risk="medium",
            rollback="Re-enable the flag once the fix is verified.",
        )
    if not actions:
        add(
            "restart_service",
            "Restart the affected service",
            {"reason": "clear in-memory failure state"},
            expected="Error rate returns to baseline after the rolling restart.",
            risk="medium",
            rollback="Restart is idempotent; if errors persist, escalate to rollback.",
        )
    return actions[:4]


class RemediationPlannerAgent(Agent):
    name = "remediation_planner"
    title = "Remediation Planner Agent"

    def run(self, ctx: AgentContext) -> AgentOutcome:
        root_cause = ctx.finding("root_cause")
        investigation = ctx.finding("investigation")
        incident = ctx.tools.incident_context().data
        service_name = (incident.get("service") or {}).get("name") or "affected-service"
        statement = str(root_cause.get("root_cause") or incident["title"])

        proposed = _choose_actions(statement, service_name)
        risk_level = "high" if any(item["risk_level"] == "high" for item in proposed) else "medium"
        runbooks = investigation.get("runbook_references") or []

        mock_payload = {
            "title": f"Remediation for {incident['reference']}: {statement[:80]}",
            "summary": (
                f"Plan derived from root cause hypothesis with confidence "
                f"{root_cause.get('confidence', 0)}. All actions require human approval "
                "and execute in the simulated environment only."
            ),
            "actions": proposed,
            "risk_level": risk_level,
            "requires_approval": True,
            "rollback_steps": [
                "Stop if verification shows no improvement after the first action.",
                "Revert the most recent configuration change.",
                "Escalate to the service owner with the evidence bundle.",
            ],
            "verification_criteria": [
                "Error rate below 1% for five consecutive minutes.",
                "p99 latency back within the service SLO.",
                "No new critical log patterns in the incident window.",
            ],
            "runbook_references": runbooks[:5],
            "estimated_duration_seconds": 300 + 120 * len(proposed),
        }

        merged, degraded = self.ask(
            ctx,
            instruction=(
                "Produce a remediation plan. Return JSON with keys: title, summary, actions "
                "(max 4, each with action_type from the allow-list, title, description, parameters, "
                "risk_level, requires_approval, expected_result, rollback_guidance), risk_level, "
                "requires_approval, rollback_steps, verification_criteria, runbook_references, "
                "estimated_duration_seconds. Never invent action types."
            ),
            sections=[
                ("root_cause", str(root_cause)),
                ("incident", str(incident)),
                ("allowed_actions", str(action_catalog_payload())),
                ("runbook_references", str(runbooks)),
            ],
            mock_payload=mock_payload,
        )

        raw_actions = merged.get("actions")
        actions: list[dict] = []
        rejected: list[str] = []
        if isinstance(raw_actions, list):
            for item in raw_actions[:6]:
                cleaned = sanitize_action(item)
                if cleaned is None:
                    if isinstance(item, dict) and item.get("action_type"):
                        rejected.append(str(item["action_type"])[:60])
                    continue
                if any(existing["action_type"] == cleaned["action_type"] for existing in actions):
                    continue
                actions.append(cleaned)
        if not actions:
            actions = [sanitize_action(item) for item in proposed]
            actions = [item for item in actions if item is not None]

        output = {
            "title": str(merged.get("title") or mock_payload["title"])[:255],
            "summary": str(merged.get("summary") or mock_payload["summary"])[:2000],
            "actions": actions[:4],
            "risk_level": str(merged.get("risk_level") or risk_level),
            "requires_approval": True,
            "rollback_steps": [
                str(value)[:400] for value in (merged.get("rollback_steps") or [])
            ][:8],
            "verification_criteria": [
                str(value)[:400] for value in (merged.get("verification_criteria") or [])
            ][:8],
            "runbook_references": [
                str(value)[:160] for value in (merged.get("runbook_references") or [])
            ][:6],
            "estimated_duration_seconds": int(merged.get("estimated_duration_seconds") or 300),
            "rejected_action_types": rejected,
            "confidence": clamp_confidence(root_cause.get("confidence"), 0.4),
            "llm_degraded": degraded,
        }

        evidence = [
            EvidenceDraft(
                kind="plan",
                title="Remediation plan drafted",
                description=output["summary"],
                source_type="agent",
                source_ref={"actions": [item["action_type"] for item in actions]},
                relevance=0.7,
            )
        ]
        for reference in output["runbook_references"][:3]:
            evidence.append(
                EvidenceDraft(
                    kind="runbook_reference",
                    title=f"Runbook: {reference}",
                    description="Runbook cited while planning remediation",
                    source_type="knowledge_document",
                    source_ref={"title": reference},
                    relevance=0.5,
                )
            )

        return AgentOutcome(
            summary=f"Plan ready with {len(actions)} action(s) awaiting approval",
            output=output,
            evidence=evidence,
        )
