"""Reporting agent: assemble the post-incident report.

The report is generated from structured run state, not from free prose, so every
section is reproducible. Markdown is the canonical artefact: it renders in the
app, exports to PDF and can be pasted into a ticket.
"""

from __future__ import annotations

from datetime import datetime

from app.agents.base import Agent, AgentContext, AgentOutcome, EvidenceDraft
from app.core.timeutils import iso, sort_key, utcnow


def _bullet_list(values: list, *, limit: int = 8) -> list[str]:
    return [f"- {str(value)[:400]}" for value in values[:limit]]


class ReportingAgent(Agent):
    name = "reporting"
    title = "Reporting Agent"

    def run(self, ctx: AgentContext) -> AgentOutcome:
        incident = ctx.tools.incident_context().data
        intake = ctx.finding("intake")
        investigation = ctx.finding("investigation")
        root_cause = ctx.finding("root_cause")
        plan = ctx.finding("remediation_planner")
        action = ctx.finding("action")
        verification = ctx.finding("verification")

        generated_at = utcnow()
        evidence_rows = []
        for item in getattr(ctx.run, "evidence", []) or []:
            evidence_rows.append(
                {
                    "kind": item.kind,
                    "title": item.title,
                    "description": (item.description or "")[:500],
                    "source_type": item.source_type,
                }
            )

        timeline = [
            {
                "at": iso(event.created_at),
                "type": event.event_type,
                "message": event.message,
            }
            for event in sorted(ctx.incident.events, key=lambda item: sort_key(item.created_at))[
                -25:
            ]
        ]

        content = {
            "reference": incident["reference"],
            "title": incident["title"],
            "severity": incident["severity"],
            "status": incident["status"],
            "service": (incident.get("service") or {}).get("name"),
            "generated_at": iso(generated_at),
            "simulated": True,
            "overview": {
                "summary": intake.get("summary", ""),
                "impact": intake.get("impact", "") or incident.get("impact_summary", ""),
                "detected_at": incident.get("detected_at"),
                "severity_assessment": intake.get("severity_assessment"),
                "affected_services": intake.get("affected_services", []),
            },
            "investigation": {
                "narrative": investigation.get("narrative", ""),
                "signals": investigation.get("signals", []),
                "hypotheses": investigation.get("hypotheses", []),
                "correlated_services": investigation.get("correlated_services", []),
            },
            "root_cause": {
                "statement": root_cause.get("root_cause", ""),
                "confidence": root_cause.get("confidence"),
                "reasoning_steps": root_cause.get("reasoning_steps", []),
                "contributing_factors": root_cause.get("contributing_factors", []),
                "unknowns": root_cause.get("unknowns", []),
            },
            "remediation": {
                "title": plan.get("title", ""),
                "summary": plan.get("summary", ""),
                "risk_level": plan.get("risk_level"),
                "actions": plan.get("actions", []),
                "rollback_steps": plan.get("rollback_steps", []),
                "verification_criteria": plan.get("verification_criteria", []),
                "runbook_references": plan.get("runbook_references", []),
                "executions": action.get("executions", []),
                "simulated": True,
            },
            "verification": {
                "outcome": verification.get("outcome", "inconclusive"),
                "summary": verification.get("summary", ""),
                "checks": verification.get("checks", []),
                "simulated": True,
            },
            "timeline": timeline,
            "evidence": evidence_rows[:25],
        }

        markdown = self._to_markdown(content)
        mock_payload = {
            "executive_summary": (
                f"{incident['reference']} ({incident['severity']}) affected "
                f"{(incident.get('service') or {}).get('name', 'an unknown service')}. "
                f"{root_cause.get('root_cause', 'Root cause undetermined.')} "
                f"Verification outcome: {verification.get('outcome', 'inconclusive')} "
                "(simulated environment)."
            ),
            "lessons_learned": [
                "Add or refine alerting for the dominant error pattern.",
                "Automate the first remediation step behind approval.",
                "Verify runbook coverage for the affected service.",
            ],
            "follow_up_actions": [
                "Review thresholds that allowed the error rate to grow unnoticed.",
                "Schedule a post-incident review with the service owner.",
            ],
        }

        merged, degraded = self.ask(
            ctx,
            instruction=(
                "Write the executive summary and lessons learned for the post-incident report. "
                "Return JSON with keys: executive_summary, lessons_learned, follow_up_actions. "
                "Be factual and concise; do not invent events."
            ),
            sections=[
                ("incident", str(incident)),
                ("root_cause", str(root_cause)),
                ("verification", str(verification)),
                ("timeline", str(timeline)),
            ],
            mock_payload=mock_payload,
        )

        content["executive_summary"] = str(
            merged.get("executive_summary") or mock_payload["executive_summary"]
        )[:2000]
        content["lessons_learned"] = [
            str(value)[:400] for value in (merged.get("lessons_learned") or [])
        ][:8]
        content["follow_up_actions"] = [
            str(value)[:400] for value in (merged.get("follow_up_actions") or [])
        ][:8]

        markdown = self._to_markdown(content)
        summary = content["executive_summary"]

        evidence = [
            EvidenceDraft(
                kind="report",
                title="Post-incident report generated",
                description=summary,
                source_type="report",
                source_ref={"reference": incident["reference"], "simulated": True},
                relevance=0.9,
            )
        ]

        return AgentOutcome(
            summary="Post-incident report assembled",
            output={
                "title": f"Post-incident report — {incident['reference']}: {incident['title']}"[:255],
                "summary": summary,
                "content": content,
                "content_markdown": markdown,
                "generated_at": generated_at,
                "llm_degraded": degraded,
            },
            evidence=evidence,
        )

    # ------------------------------------------------------------------ render
    @staticmethod
    def _to_markdown(content: dict) -> str:
        lines: list[str] = []
        lines.append(f"# Post-incident report — {content['reference']}")
        lines.append("")
        lines.append(f"**Title:** {content['title']}  ")
        lines.append(f"**Severity:** {content['severity']}  ")
        lines.append(f"**Status:** {content['status']}  ")
        lines.append(f"**Service:** {content.get('service') or 'n/a'}  ")
        lines.append(f"**Generated:** {content['generated_at']}  ")
        lines.append("**Environment:** simulated (no production system was modified)")
        lines.append("")
        lines.append("## Executive summary")
        lines.append("")
        lines.append(content.get("executive_summary") or content["overview"].get("summary", ""))
        lines.append("")
        lines.append("## Impact")
        lines.append("")
        lines.append(content["overview"].get("impact") or "Impact not quantified.")
        lines.extend(_bullet_list(content["overview"].get("affected_services", []), limit=10))
        lines.append("")
        lines.append("## Timeline")
        lines.append("")
        for entry in content.get("timeline", []):
            lines.append(f"- `{entry['at']}` **{entry['type']}** — {entry['message']}")
        lines.append("")
        lines.append("## Investigation")
        lines.append("")
        lines.append(content["investigation"].get("narrative") or "No investigation narrative.")
        lines.append("")
        for hypothesis in content["investigation"].get("hypotheses", []):
            lines.append(
                f"- **{hypothesis.get('id', 'H')}** ({hypothesis.get('confidence', 0)}): "
                f"{hypothesis.get('statement', '')}"
            )
        lines.append("")
        lines.append("## Root cause")
        lines.append("")
        root = content["root_cause"]
        lines.append(root.get("statement") or "Undetermined.")
        lines.append("")
        lines.append(f"Confidence: **{root.get('confidence', 0)}**")
        lines.append("")
        for step in root.get("reasoning_steps", []):
            lines.append(
                f"1. **{step.get('step', 'Step')}** — {step.get('detail', '')} "
                f"_(evidence: {step.get('evidence', 'n/a')})_"
            )
        if root.get("unknowns"):
            lines.append("")
            lines.append("Unknowns:")
            lines.extend(_bullet_list(root["unknowns"]))
        lines.append("")
        lines.append("## Remediation plan (simulated)")
        lines.append("")
        lines.append(content["remediation"].get("summary") or "No plan recorded.")
        lines.append("")
        for item in content["remediation"].get("actions", []):
            lines.append(
                f"- `{item.get('action_type')}` — {item.get('title')} "
                f"(risk: {item.get('risk_level')}, approval: "
                f"{'required' if item.get('requires_approval') else 'not required'})"
            )
        lines.append("")
        lines.append("### Executions")
        lines.append("")
        executions = content["remediation"].get("executions", [])
        if not executions:
            lines.append("No execution was recorded (awaiting approval or not approved).")
        for execution in executions:
            lines.append(
                f"- {execution.get('title')} — **{execution.get('status')}** "
                f"in {execution.get('duration_ms', 0)} ms (simulated)"
            )
        lines.append("")
        lines.append("## Verification")
        lines.append("")
        lines.append(content["verification"].get("summary") or "No verification recorded.")
        lines.append("")
        for check in content["verification"].get("checks", []):
            status = "PASS" if check.get("passed") else "FAIL"
            lines.append(f"- [{status}] {check.get('name')}: {check.get('detail')}")
        lines.append("")
        if content.get("lessons_learned"):
            lines.append("## Lessons learned")
            lines.append("")
            lines.extend(_bullet_list(content["lessons_learned"]))
            lines.append("")
        if content.get("follow_up_actions"):
            lines.append("## Follow-up actions")
            lines.append("")
            lines.extend(_bullet_list(content["follow_up_actions"]))
            lines.append("")
        lines.append("## Evidence appendix")
        lines.append("")
        for item in content.get("evidence", []):
            lines.append(
                f"- **{item.get('kind')}** — {item.get('title')} "
                f"({item.get('source_type')})"
            )
        lines.append("")
        return "\n".join(lines)


def report_filename(reference: str, generated_at: datetime | None = None) -> str:
    stamp = (generated_at or utcnow()).strftime("%Y%m%d-%H%M%S")
    safe = "".join(char for char in reference if char.isalnum() or char in "-_") or "incident"
    return f"{safe}-report-{stamp}.pdf"
