"""Post-incident reports: generate, read, export to Markdown, CSV and PDF.

Reports are assembled from persisted facts (incident, run state, plan,
executions, timeline, evidence) rather than re-asking a model, so regenerating
a report never changes the underlying story. ``version`` increments on every
regeneration and old versions are kept for audit purposes.
"""

from __future__ import annotations

import csv
import io
import uuid

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.core.timeutils import iso, utcnow
from app.db.models.agent import AgentRun, EvidenceItem
from app.db.models.enums import ReportStatus
from app.db.models.identity import User
from app.db.models.incident import Incident
from app.db.models.report import IncidentReport
from app.repositories.agents import AgentRunRepository
from app.repositories.incidents import IncidentRepository
from app.repositories.remediation import ExecutionRepository, RemediationPlanRepository
from app.repositories.reports import ReportRepository
from app.schemas.common import Page
from app.schemas.report import ReportGenerateRequest, ReportListItem, ReportResponse
from app.services.audit_service import record_audit

_OPERATOR_ROLES = {"admin", "engineer"}
_EXPORT_CONTENT_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "markdown": "text/markdown; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "pdf": "application/pdf",
}


class ReportService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.reports = ReportRepository(db)
        self.incidents = IncidentRepository(db)
        self.runs = AgentRunRepository(db)
        self.plans = RemediationPlanRepository(db)
        self.executions = ExecutionRepository(db)

    # ------------------------------------------------------------------- reads
    def list_reports(
        self,
        actor: User,
        *,
        incident_id: uuid.UUID | None = None,
        report_type: str | None = None,
        status: str | None = None,
        query: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> Page[ReportListItem]:
        result = self.reports.search(
            organization_id=actor.organization_id,
            incident_id=incident_id,
            report_type=report_type,
            status=status,
            query=query,
            page=page,
            page_size=page_size,
        )
        items = [ReportListItem.of(report) for report in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_report(self, actor: User, report_id: uuid.UUID) -> ReportResponse:
        return ReportResponse.of(self._report_or_404(actor, report_id))

    def latest_for_incident(self, actor: User, incident_id: uuid.UUID) -> ReportResponse:
        self._incident_or_404(actor, incident_id)
        report = self.reports.latest_for_incident(incident_id)
        if report is None:
            raise NotFoundError("No report has been generated for this incident yet.")
        return ReportResponse.of(report)

    # ----------------------------------------------------------------- generate
    def generate(
        self,
        actor: User,
        payload: ReportGenerateRequest,
        request: Request | None = None,
    ) -> ReportResponse:
        if actor.role_names.isdisjoint(_OPERATOR_ROLES):
            raise PermissionDeniedError(
                "Only administrators and engineers can generate reports."
            )
        incident = self._incident_or_404(actor, payload.incident_id)
        if incident.status not in {"resolved", "closed", "failed"}:
            raise ConflictError(
                "A post-incident report can only be generated once the incident is "
                "resolved, closed or failed.",
                details={"status": str(incident.status)},
            )

        run = self.runs.latest_for_incident(incident.id)
        plan = self.plans.latest_for_incident(incident.id)
        executions = self.executions.list_for_incident(incident.id)
        evidence = list(
            self.db.execute(
                select(EvidenceItem)
                .where(EvidenceItem.incident_id == incident.id)
                .order_by(EvidenceItem.sequence)
                .limit(40)
            ).scalars()
        )

        content = self._build_content(
            incident,
            run=run,
            plan=plan,
            executions=executions,
            evidence=evidence,
            include_timeline=payload.include_timeline,
            include_evidence=payload.include_evidence,
        )
        markdown = self._to_markdown(content)

        report = IncidentReport(
            organization_id=incident.organization_id,
            incident_id=incident.id,
            agent_run_id=run.id if run is not None else None,
            report_type=payload.report_type,
            status=ReportStatus.GENERATED,
            title=(payload.title or content["title"])[:255],
            summary=content["executive_summary"][:4000],
            content=content,
            content_markdown=markdown,
            version=self.reports.next_version(incident.id),
            generated_by_agent="reporting",
            generated_by_id=actor.id,
            is_sample=incident.is_sample,
        )
        self.db.add(report)
        self.db.flush()

        self.incidents.add_timeline_event(
            incident,
            event_type="report_generated",
            message=f"Post-incident report v{report.version} generated",
            actor_id=actor.id,
            data={"report_id": str(report.id)},
        )
        record_audit(
            self.db,
            action="report.generated",
            entity_type="report",
            entity_id=report.id,
            description=f"Report v{report.version} generated for {incident.reference}",
            actor=actor,
            request=request,
            data={"incident_id": str(incident.id), "version": report.version},
        )
        self.db.commit()
        return ReportResponse.of(self._report_or_404(actor, report.id))

    # ------------------------------------------------------------------ export
    def export(
        self, actor: User, report_id: uuid.UUID, fmt: str
    ) -> tuple[bytes, str, str]:
        """Return ``(payload, content_type, filename)`` for a download."""
        report = self._report_or_404(actor, report_id)
        incident = self.db.get(Incident, report.incident_id)
        reference = incident.reference if incident is not None else "incident"
        stamp = (report.created_at or utcnow()).strftime("%Y%m%d-%H%M%S")
        base = f"{reference}-report-v{report.version}-{stamp}"

        if fmt in {"md", "markdown"}:
            return (
                report.content_markdown.encode("utf-8"),
                _EXPORT_CONTENT_TYPES[fmt],
                f"{base}.md",
            )
        if fmt == "csv":
            return (
                _render_csv(report).encode("utf-8-sig"),
                _EXPORT_CONTENT_TYPES["csv"],
                f"{base}.csv",
            )
        if fmt == "pdf":
            return (
                _render_pdf(report, reference),
                _EXPORT_CONTENT_TYPES["pdf"],
                f"{base}.pdf",
            )
        raise ConflictError(
            f"Unsupported export format '{fmt}'.",
            details={"allowed": sorted(_EXPORT_CONTENT_TYPES)},
        )

    # ------------------------------------------------------------------ helpers
    def _build_content(
        self,
        incident: Incident,
        *,
        run: AgentRun | None,
        plan,
        executions: list,
        evidence: list,
        include_timeline: bool,
        include_evidence: bool,
    ) -> dict:
        agent_state = (run.checkpoint or {}).get("state", {}) if run is not None else {}
        intake = agent_state.get("intake") or {}
        root_cause = agent_state.get("root_cause") or {}
        verification = agent_state.get("verification") or {}
        investigation = agent_state.get("investigation") or {}

        duration_minutes = None
        if incident.resolved_at is not None and incident.detected_at is not None:
            from app.core.timeutils import ensure_utc

            detected = ensure_utc(incident.detected_at)
            resolved = ensure_utc(incident.resolved_at)
            if detected is not None and resolved is not None:
                duration_minutes = round((resolved - detected).total_seconds() / 60, 1)

        timeline = []
        if include_timeline:
            timeline = [
                {
                    "at": iso(event.created_at),
                    "type": event.event_type,
                    "actor": event.actor_type,
                    "message": event.message,
                }
                for event in incident.events[-60:]
            ]

        actions = []
        if plan is not None:
            actions = [
                {
                    "sequence": action.sequence,
                    "action_type": action.action_type,
                    "title": action.title,
                    "risk_level": action.risk_level,
                    "requires_approval": action.requires_approval,
                    "status": action.status,
                }
                for action in sorted(plan.actions, key=lambda item: item.sequence)
            ]

        execution_rows = [
            {
                "action_type": execution.result.get("action_type") if execution.result else None,
                "status": execution.status,
                "duration_ms": execution.duration_ms,
                "simulated": execution.is_simulated,
                "output": (execution.output or "")[:600],
                "metrics_before": execution.metrics_before or {},
                "metrics_after": execution.metrics_after or {},
            }
            for execution in executions
        ]

        evidence_rows = []
        if include_evidence:
            evidence_rows = [
                {
                    "kind": item.kind,
                    "title": item.title,
                    "source_type": item.source_type,
                    "relevance": item.relevance,
                }
                for item in evidence[:25]
            ]

        title = f"Post-incident report — {incident.reference}: {incident.title}"
        executive_summary = (
            f"{incident.reference} ({incident.severity}) affected "
            f"{(incident.service.name if incident.service else 'an unknown service')}. "
            f"{incident.root_cause_summary or root_cause.get('root_cause') or 'Root cause not recorded.'} "
            f"Remediation was executed in a simulated environment "
            f"({run.verification_outcome if run is not None else 'not verified'})."
        )

        return {
            "reference": incident.reference,
            "title": title,
            "severity": incident.severity,
            "status": incident.status,
            "service": incident.service.name if incident.service else None,
            "generated_at": iso(utcnow()),
            "simulated": True,
            "executive_summary": executive_summary,
            "overview": {
                "summary": intake.get("summary") or incident.description,
                "impact": incident.impact_summary or intake.get("impact") or "",
                "detected_at": iso(incident.detected_at),
                "acknowledged_at": iso(incident.acknowledged_at),
                "resolved_at": iso(incident.resolved_at),
                "time_to_resolve_minutes": duration_minutes,
                "root_cause": incident.root_cause_summary,
                "root_cause_confidence": incident.root_cause_confidence,
            },
            "investigation": {
                "narrative": investigation.get("narrative", ""),
                "hypotheses": investigation.get("hypotheses", []),
                "signals": investigation.get("signals", []),
            },
            "remediation": {
                "plan_status": plan.status if plan is not None else None,
                "risk_level": plan.risk_level if plan is not None else None,
                "summary": plan.summary if plan is not None else "",
                "rollback_steps": list(plan.rollback_steps or []) if plan is not None else [],
                "verification_criteria": (
                    list(plan.verification_criteria or []) if plan is not None else []
                ),
                "actions": actions,
                "executions": execution_rows,
                "simulated": True,
            },
            "verification": {
                "outcome": (
                    run.verification_outcome if run is not None else verification.get("outcome")
                )
                or "inconclusive",
                "summary": verification.get("summary", ""),
                "checks": verification.get("checks", []),
                "simulated": True,
            },
            "agent_run": {
                "id": str(run.id) if run is not None else None,
                "status": run.status if run is not None else None,
                "total_tokens": (
                    (run.total_prompt_tokens + run.total_completion_tokens)
                    if run is not None
                    else 0
                ),
                "estimated_cost_usd": run.estimated_cost_usd if run is not None else 0.0,
                "llm_provider": run.llm_provider if run is not None else None,
            },
            "lessons_learned": [
                "Alert earlier on the dominant error pattern observed during intake.",
                "Keep the first remediation step approved and ready to run.",
                "Confirm runbook coverage for the affected service.",
            ],
            "follow_up_actions": [
                "Review alert thresholds that allowed the error rate to grow.",
                "Schedule the post-incident review with the service owner.",
            ],
            "timeline": timeline,
            "evidence": evidence_rows,
        }

    @staticmethod
    def _to_markdown(content: dict) -> str:
        overview = content["overview"]
        resolve_minutes = overview.get("time_to_resolve_minutes")
        lines = [
            f"# {content['title']}",
            "",
            f"**Severity:** {content['severity']}  ",
            f"**Status:** {content['status']}  ",
            f"**Service:** {content.get('service') or 'n/a'}  ",
            f"**Generated:** {content['generated_at']}  ",
            "**Environment:** simulated (no production system was modified)",
            "",
            "## Executive summary",
            "",
            content["executive_summary"],
            "",
            "## Impact",
            "",
            overview.get("impact") or "Impact not quantified.",
            "",
            f"- Detected: {overview.get('detected_at') or 'unknown'}",
            f"- Acknowledged: {overview.get('acknowledged_at') or 'not acknowledged'}",
            f"- Resolved: {overview.get('resolved_at') or 'not resolved'}",
            f"- Time to resolve: "
            f"{resolve_minutes if resolve_minutes is not None else 'n/a'} minutes",
            "",
            "## Root cause",
            "",
            overview.get("root_cause") or "Not recorded.",
            "",
            f"Confidence: **{overview.get('root_cause_confidence') or 0}**",
            "",
        ]

        investigation = content["investigation"]
        if investigation.get("narrative"):
            lines += ["## Investigation", "", investigation["narrative"], ""]
        for hypothesis in investigation.get("hypotheses", [])[:8]:
            lines.append(
                f"- **{hypothesis.get('id', 'H')}** ({hypothesis.get('confidence', 0)}): "
                f"{hypothesis.get('statement', '')}"
            )
        if investigation.get("hypotheses"):
            lines.append("")

        remediation = content["remediation"]
        lines += ["## Remediation (simulated)", "", remediation.get("summary") or "No plan.", ""]
        for action in remediation.get("actions", []):
            lines.append(
                f"- `{action.get('action_type')}` — {action.get('title')} "
                f"(risk: {action.get('risk_level')}, status: {action.get('status')})"
            )
        lines.append("")
        lines.append("### Executions")
        lines.append("")
        if not remediation.get("executions"):
            lines.append("No execution was recorded.")
        for execution in remediation.get("executions", []):
            lines.append(
                f"- {execution.get('action_type') or 'action'}: **{execution.get('status')}** "
                f"in {execution.get('duration_ms') or 0} ms (simulated)"
            )
        lines.append("")

        verification = content["verification"]
        lines += [
            "## Verification",
            "",
            f"Outcome: **{verification.get('outcome')}**",
            "",
            verification.get("summary") or "No verification summary.",
            "",
        ]
        for check in verification.get("checks", []):
            lines.append(
                f"- [{'PASS' if check.get('passed') else 'FAIL'}] "
                f"{check.get('name')}: {check.get('detail')}"
            )
        lines.append("")

        if content.get("lessons_learned"):
            lines += ["## Lessons learned", ""]
            lines += [f"- {value}" for value in content["lessons_learned"]]
            lines.append("")
        if content.get("follow_up_actions"):
            lines += ["## Follow-up actions", ""]
            lines += [f"- {value}" for value in content["follow_up_actions"]]
            lines.append("")
        if content.get("timeline"):
            lines += ["## Timeline", ""]
            for entry in content["timeline"]:
                lines.append(f"- `{entry['at']}` **{entry['type']}** — {entry['message']}")
            lines.append("")
        if content.get("evidence"):
            lines += ["## Evidence appendix", ""]
            for item in content["evidence"]:
                lines.append(
                    f"- **{item.get('kind')}** — {item.get('title')} ({item.get('source_type')})"
                )
            lines.append("")
        return "\n".join(lines)

    def _report_or_404(self, actor: User, report_id: uuid.UUID) -> IncidentReport:
        report = self.reports.get_for_org(actor.organization_id, report_id)
        if report is None:
            raise NotFoundError("Report not found.")
        return report

    def _incident_or_404(self, actor: User, incident_id: uuid.UUID) -> Incident:
        incident = self.incidents.get_for_org(actor.organization_id, incident_id)
        if incident is None:
            raise NotFoundError("Incident not found.")
        return incident


def _render_csv(report: IncidentReport) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["section", "field", "value"])
    content = report.content or {}

    def write_rows(section: str, mapping: dict) -> None:
        for key, value in mapping.items():
            if isinstance(value, (list, dict)):
                continue
            writer.writerow([section, key, "" if value is None else str(value)])

    write_rows("report", {"title": report.title, "version": report.version})
    for key, value in content.items():
        if key in {"timeline", "evidence"}:
            continue
        if isinstance(value, dict):
            write_rows(key, value)
        elif isinstance(value, list):
            for index, item in enumerate(value, start=1):
                writer.writerow([key, f"item_{index}", str(item)])
        else:
            writer.writerow(["report", key, "" if value is None else str(value)])

    for event in content.get("timeline", []):
        writer.writerow(
            ["timeline", event.get("type", ""), f"{event.get('at', '')} — {event.get('message', '')}"]
        )
    for item in content.get("evidence", []):
        writer.writerow(
            ["evidence", item.get("kind", ""), f"{item.get('title', '')} ({item.get('source_type', '')})"]
        )
    return buffer.getvalue()


def _render_pdf(report: IncidentReport, reference: str) -> bytes:
    """Render the Markdown body with ReportLab.

    The Markdown is produced by ``_to_markdown``, so the subset handled here is
    small and predictable: headings, bullet lists and plain paragraphs.
    """
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        ListFlowable,
        ListItem,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
    )

    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"{reference} post-incident report",
        author="AgentOps Intelligence",
    )
    styles = getSampleStyleSheet()
    body = ParagraphStyle(
        "Body", parent=styles["BodyText"], fontSize=9.5, leading=14, spaceAfter=4
    )
    h1 = ParagraphStyle(
        "H1", parent=styles["Heading1"], fontSize=17, leading=21, textColor=colors.HexColor("#0F172A")
    )
    h2 = ParagraphStyle(
        "H2", parent=styles["Heading2"], fontSize=12.5, leading=16, textColor=colors.HexColor("#155E75")
    )
    bullet = ParagraphStyle("Bullet", parent=body, leftIndent=4)

    story: list = []
    bullets: list = []

    def flush_bullets() -> None:
        nonlocal bullets
        if bullets:
            story.append(
                ListFlowable(
                    [ListItem(Paragraph(item, bullet), leftIndent=12) for item in bullets],
                    bulletType="bullet",
                    start="circle",
                    leftIndent=12,
                )
            )
            story.append(Spacer(1, 4))
            bullets = []

    for raw_line in report.content_markdown.splitlines():
        line = raw_line.rstrip()
        if not line:
            flush_bullets()
            story.append(Spacer(1, 3))
            continue
        if line.startswith("### "):
            flush_bullets()
            story.append(Paragraph(escape(line[4:]), h2))
        elif line.startswith("## "):
            flush_bullets()
            story.append(Spacer(1, 6))
            story.append(Paragraph(escape(line[3:]), h2))
        elif line.startswith("# "):
            flush_bullets()
            story.append(Paragraph(escape(line[2:]), h1))
            story.append(Spacer(1, 8))
        elif line.startswith(("- ", "* ")):
            bullets.append(escape(line[2:]))
        else:
            flush_bullets()
            text = escape(line).replace("&amp;", "&amp;")
            # Preserve the two-space Markdown line break as a real break.
            text = text.replace("  ", "<br/>")
            story.append(Paragraph(text, body))
    flush_bullets()

    if not story:
        story.append(Paragraph("This report is empty.", body))

    document.build(story)
    return buffer.getvalue()


__all__ = ["ReportService"]
