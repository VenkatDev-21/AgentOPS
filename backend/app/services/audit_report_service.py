"""Final audit report assembly.

The report is generated deterministically from stored findings, investigations
and patch records. It never invents checks, source locations or AI output; every
limitation (sandbox availability, static-only validation, deterministic AI) is
stated explicitly.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFoundError
from app.core.redaction import redact
from app.core.timeutils import utcnow
from app.db.models.code import ScanJob
from app.db.models.enums import SEVERITY_WEIGHT, Severity
from app.db.models.identity import User
from app.repositories.code_intelligence import RepositoryRepository
from app.schemas.code_intelligence import (
    AuditReportFinding,
    AuditReportResponse,
    AuditReportValidation,
    CodeInvestigationResponse,
    FindingDetail,
    PatchSummary,
)
from app.services import audit_modules
from app.services.audit_taxonomy import (
    LAYER_LABELS,
    LAYERS,
    business_impact,
    detection_source,
)
from app.services.code_capabilities import capabilities
from app.services.code_finding_service import CodeFindingService
from app.services.developer_assistant import DeveloperAssistantService

_LAYER_RECOMMENDATIONS: dict[str, str] = {
    "frontend": (
        "Frontend: resolve browser-security findings at the layer that serves the page "
        "(CSP/HSTS/cookie flags often live in hosting config) and add lint/type/test checks "
        "once a sandbox runner is available."
    ),
    "backend": (
        "Backend: enable an isolated sandbox runner to execute ruff, pyright, bandit and pytest, "
        "and review authentication, authorization and input-validation paths manually."
    ),
    "api": (
        "API: verify access control, input validation, rate limiting and webhook signatures on "
        "every route; deployed API probes only cover same-host responses."
    ),
    "database": (
        "Database: replace string-built SQL with parameterised queries and review database "
        "access control and configuration manually."
    ),
    "deployment": (
        "Deployment: review HTTPS/TLS and security headers at the CDN/proxy/configuration layer, "
        "cross-check deployed responses against source configuration and redeploy after changes."
    ),
    "dependencies": (
        "Dependencies: run pip-audit/npm-audit in an isolated environment, upgrade vulnerable "
        "packages and move hardcoded secrets to secret configuration."
    ),
}


def _latest_investigation(finding: FindingDetail) -> CodeInvestigationResponse | None:
    if not finding.investigations:
        return None
    return max(finding.investigations, key=lambda item: item.created_at)


def _latest_patch(finding: FindingDetail) -> PatchSummary | None:
    if not finding.patches:
        return None
    return max(finding.patches, key=lambda item: item.created_at)


def _severity_order(severity: str) -> int:
    return SEVERITY_WEIGHT.get(severity, 9)


class AuditReportService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.findings = CodeFindingService(db)
        self.repositories = RepositoryRepository(db)
        self.assistant = DeveloperAssistantService(db)

    def build(
        self, actor: User, repository_id: uuid.UUID | None = None
    ) -> AuditReportResponse:
        repositories = list(self.repositories.all_for_org(actor.organization_id))
        scope_repo = None
        if repository_id is not None:
            scope_repo = self.repositories.get_for_org(actor.organization_id, repository_id)
            if scope_repo is None:
                raise NotFoundError("Repository not found.")
            repositories = [scope_repo]
        targets = []
        for repo in repositories:
            target = repo.full_name
            if repo.website_url:
                target += f" (website: {repo.website_url})"
            targets.append(target)

        collected = []
        page = 1
        while True:
            result = self.findings.list_findings(
                actor,
                repository_id=repository_id,
                sort="newest",
                page=page,
                page_size=200,
            )
            collected.extend(result.items)
            if len(collected) >= result.total or not result.items or len(collected) >= 1000:
                break
            page += 1
        total_recorded = len(collected)
        collected.sort(
            key=lambda item: (
                _severity_order(item.severity),
                -item.last_seen_at.timestamp() if item.last_seen_at else 0,
            )
        )

        # Counts are computed from the complete list before any cap.
        counts_by_severity = {str(level): 0 for level in Severity}
        counts_by_layer = {layer: 0 for layer in LAYERS}
        counts_by_status: dict[str, int] = {}
        for summary in collected:
            counts_by_severity[summary.severity] = counts_by_severity.get(summary.severity, 0) + 1
            counts_by_status[summary.status] = counts_by_status.get(summary.status, 0) + 1
            for layer in summary.affected_layers:
                if layer in counts_by_layer:
                    counts_by_layer[layer] += 1

        report_findings: list[AuditReportFinding] = []
        patch_records: dict[uuid.UUID, PatchSummary] = {}
        for summary in collected[:200]:
            detail = self.findings.get_finding(actor, summary.id)
            investigation = _latest_investigation(detail)
            patch = _latest_patch(detail)
            if patch is not None:
                patch_records[patch.id] = patch
            assistant = self.assistant.generate(actor, detail.id)
            layers = list(detail.affected_layers or [])
            if detail.file_path:
                location = detail.file_path
                if detail.start_line:
                    location += f":{detail.start_line}"
                    if detail.end_line and detail.end_line != detail.start_line:
                        location += f"-{detail.end_line}"
            elif investigation is not None and investigation.where_exactly:
                location = investigation.where_exactly
            else:
                location = assistant.location if assistant.location != "No source location recorded" else ""
            root_cause = ""
            if investigation is not None:
                root_cause = investigation.technical_root_cause or investigation.root_cause
            if not root_cause:
                root_cause = self.findings._deterministic_root_cause(detail)
            evidence = dict(detail.evidence or {})
            if detail.snippet:
                evidence["snippet"] = detail.snippet[:800]
            instructions = [assistant.recommended_solution] + [
                step for step in assistant.validation_instructions if step != assistant.recommended_solution
            ]
            if patch is not None:
                validation_status = str(patch.validation_status or patch.status)
                if patch.validation_blocked and validation_status not in ("blocked", "static_only"):
                    validation_status = f"blocked ({validation_status})"
            else:
                validation_status = "not_started"
            report_findings.append(
                AuditReportFinding(
                    finding_id=detail.id,
                    rule_id=detail.rule_id,
                    title=detail.title,
                    severity=detail.severity,
                    confidence=detail.confidence,
                    category=detail.category,
                    status=detail.status,
                    scanner=detail.scanner,
                    kind=detail.kind,
                    repository_full_name=detail.repository_full_name,
                    affected_layers=layers,
                    primary_layer=detail.primary_layer or (layers[0] if layers else ""),
                    location=location,
                    file_path=detail.file_path,
                    start_line=detail.start_line,
                    end_line=detail.end_line,
                    evidence=evidence,
                    description=detail.description,
                    business_impact=detail.business_impact
                    or business_impact(
                        scanner=detail.scanner,
                        rule_id=detail.rule_id,
                        category=detail.category,
                        severity=detail.severity,
                        layers=layers,
                    ),
                    false_positive_considerations=list(detail.false_positive_considerations or []),
                    detection_source=detail.detection_source
                    or detection_source(scanner=detail.scanner, rule_id=detail.rule_id),
                    root_cause=redact(root_cause).text[:4000],
                    developer_instructions=[redact(item).text[:2000] for item in instructions[:8]],
                    recommended_remediation=assistant.recommended_solution,
                    suggested_fix=assistant.suggested_patch,
                    validation_status=validation_status,
                    last_seen_at=detail.last_seen_at,
                )
            )

        modules = audit_modules.catalog()
        unsupported_checks: list[str] = []
        for module in modules:
            for check in module.checks:
                if check.status != "supported":
                    unsupported_checks.append(f"{module.name}: {check.name} — {check.status}")

        caps = capabilities()
        scan_rows = list(
            self.db.execute(
                select(ScanJob.status, ScanJob.execution_mode).where(
                    ScanJob.organization_id == actor.organization_id,
                    *(
                        [ScanJob.repository_id == repository_id]
                        if repository_id is not None
                        else []
                    ),
                )
            ).all()
        )
        scan_status_counts: dict[str, int] = {}
        for status_value, _mode in scan_rows:
            key = str(status_value)
            scan_status_counts[key] = scan_status_counts.get(key, 0) + 1
        scans_succeeded = scan_status_counts.get("succeeded", 0)
        scans_blocked = scan_status_counts.get("blocked", 0)
        scans_queued = scan_status_counts.get("queued", 0) + scan_status_counts.get("running", 0)

        patch_total = len(patch_records)
        patch_blocked = sum(
            1 for patch in patch_records.values() if patch.validation_blocked
        )
        patch_passed = sum(
            1 for patch in patch_records.values() if patch.validation_status == "passed"
        )
        patch_pending = max(0, patch_total - patch_blocked - patch_passed)
        if settings.sandbox_available:
            static_note = (
                "An isolated sandbox runner is configured; patch validation can execute tests "
                "when a patch is validated."
            )
        else:
            static_note = (
                "No isolated sandbox runner is configured. Patch validation is limited to static "
                "checks or marked blocked; repository scanners and tests did not execute."
            )
        validation = AuditReportValidation(
            sandbox_available=caps.sandbox_execution,
            sandbox_note=caps.sandbox_reason,
            static_only_note=static_note,
            patches_total=patch_total,
            patches_blocked=patch_blocked,
            patches_passed=patch_passed,
            patches_pending=patch_pending,
        )

        if not settings.sandbox_available:
            validation_note = (
                "No isolated sandbox runner is configured, so source scanners and tests did not execute."
            )
        else:
            validation_note = "An isolated sandbox runner is configured for source scans and test execution."
        scope_label = (
            scope_repo.full_name if scope_repo is not None else "all repositories in this organization"
        )
        nonzero_layers = [
            f"{LAYER_LABELS.get(layer, layer)} ({count})"
            for layer, count in counts_by_layer.items()
            if count
        ]
        summary_line = (
            f"Audit report for {scope_label}. {total_recorded} finding(s) recorded: "
            f"{counts_by_severity.get('critical', 0)} critical, "
            f"{counts_by_severity.get('high', 0)} high, "
            f"{counts_by_severity.get('medium', 0)} medium, "
            f"{counts_by_severity.get('low', 0)} low, "
            f"{counts_by_severity.get('info', 0)} informational. "
            f"Affected layers: {', '.join(nonzero_layers) if nonzero_layers else 'none classified'}. "
            f"Scans recorded: {len(scan_rows)} ({scans_succeeded} succeeded, {scans_blocked} blocked, "
            f"{scans_queued} queued/running). {validation_note} "
            f"AI investigations are {'live' if caps.ai_investigation else 'deterministic (no LLM called)'}."
        )
        if total_recorded > len(report_findings):
            summary_line += (
                f" The findings section lists the {len(report_findings)} most urgent findings of "
                f"{total_recorded}; counts cover all recorded findings."
            )

        recommendations: list[str] = []
        present_layers = [layer for layer, count in counts_by_layer.items() if count]
        for layer in present_layers:
            recommendation = _LAYER_RECOMMENDATIONS.get(layer)
            if recommendation and recommendation not in recommendations:
                recommendations.append(recommendation)
        if counts_by_severity.get("critical", 0) or counts_by_severity.get("high", 0):
            recommendations.insert(
                0,
                "Prioritise critical and high severity findings first; keep each fix small, review "
                "it with a second engineer and re-scan after merging.",
            )
        if not settings.sandbox_available:
            recommendations.append(
                "Configure an isolated sandbox runner (SANDBOX_EXECUTION_ENABLED, SANDBOX_RUNNER_URL, "
                "SANDBOX_RUNNER_TOKEN) to enable source scanners, dependency audits and test execution."
            )
        if not any(repo.website_url for repo in repositories):
            recommendations.append(
                "Register an authorized website URL through Connections to enable deployed header, "
                "TLS and API probe checks."
            )
        if not settings.github_configured:
            recommendations.append(
                "Configure the GitHub App integration to connect repositories directly and support "
                "approved pull-request creation."
            )
        if not caps.ai_investigation:
            recommendations.append(
                "Configure a live LLM provider if live AI root-cause narratives are required; current "
                "investigations are deterministic and labelled accordingly."
            )
        recommendations.append(
            "Do not auto-close findings: after applying a fix, re-run the relevant audit and confirm "
            "the finding is no longer reported before changing its status."
        )
        recommendations = recommendations[:8]

        residual_risks: list[str] = []
        if not settings.sandbox_available:
            residual_risks.append(
                "No isolated sandbox runner is configured: repository scanners (ruff, pyright, bandit, "
                "pytest, eslint, tsc, vitest, pip-audit, npm-audit, Java tools) did not execute."
            )
        if not caps.ai_investigation:
            residual_risks.append(
                "AI investigations use deterministic evidence analysis; no language model was called."
            )
        residual_risks.append(
            "Website audits use bounded HTTP probes without a browser: console errors, authenticated "
            "pages and unrestricted crawling are not covered."
        )
        residual_risks.append(
            "Findings without a verified source location remain hypotheses until confirmed by a developer."
        )
        residual_risks.append(
            "AgentOPS never modifies the target repository; patches require human approval before any "
            "branch push, pull request or deployment."
        )
        if total_recorded > len(report_findings):
            residual_risks.append(
                f"The findings section lists the {len(report_findings)} most urgent of "
                f"{total_recorded} recorded findings."
            )

        generated_at: datetime = utcnow()
        markdown = self._markdown(
            generated_at=generated_at,
            actor=actor,
            scope_label=scope_label,
            targets=targets,
            executive_summary=summary_line,
            counts_by_severity=counts_by_severity,
            counts_by_layer=counts_by_layer,
            counts_by_status=counts_by_status,
            findings=report_findings,
            modules=modules,
            unsupported_checks=unsupported_checks,
            validation=validation,
            recommendations=recommendations,
            residual_risks=residual_risks,
        )
        return AuditReportResponse(
            generated_at=generated_at,
            generated_by=actor.email,
            scope_repository_id=scope_repo.id if scope_repo is not None else None,
            scope_repository_full_name=scope_repo.full_name if scope_repo is not None else "",
            targets=targets,
            executive_summary=summary_line,
            counts_by_severity=counts_by_severity,
            counts_by_layer=counts_by_layer,
            counts_by_status=counts_by_status,
            findings=report_findings,
            modules=modules,
            unsupported_checks=unsupported_checks,
            validation=validation,
            recommendations=recommendations,
            residual_risks=residual_risks,
            markdown=redact(markdown).text,
        )

    def _markdown(
        self,
        *,
        generated_at: datetime,
        actor: User,
        scope_label: str,
        targets: list[str],
        executive_summary: str,
        counts_by_severity: dict[str, int],
        counts_by_layer: dict[str, int],
        counts_by_status: dict[str, int],
        findings: list[AuditReportFinding],
        modules: list,
        unsupported_checks: list[str],
        validation: AuditReportValidation,
        recommendations: list[str],
        residual_risks: list[str],
    ) -> str:
        lines: list[str] = [
            "# AgentOPS Audit Report",
            "",
            f"- Generated at: {generated_at.isoformat()}",
            f"- Generated by: {actor.email}",
            f"- Scope: {scope_label}",
            "- Targets:",
        ]
        lines.extend([f"  - {target}" for target in targets] or ["  - (no registered targets)"])
        lines.extend(
            [
                "",
                "## Executive summary",
                "",
                executive_summary,
                "",
                "## Findings by severity",
                "",
                "| Severity | Count |",
                "| --- | --- |",
            ]
        )
        for level in ("critical", "high", "medium", "low", "info"):
            lines.append(f"| {level} | {counts_by_severity.get(level, 0)} |")
        lines.extend(["", "## Findings by application layer", "", "| Layer | Count |", "| --- | --- |"])
        for layer in LAYERS:
            lines.append(f"| {LAYER_LABELS.get(layer, layer)} | {counts_by_layer.get(layer, 0)} |")
        lines.extend(["", "## Findings by status", ""])
        if counts_by_status:
            lines.extend(f"- {status}: {count}" for status, count in sorted(counts_by_status.items()))
        else:
            lines.append("- No findings recorded.")
        lines.extend(["", "## Audit scope modules and check support", ""])
        for module in modules:
            lines.append(f"- **{module.name}** — {module.status}")
            for check in module.checks:
                lines.append(f"  - [{check.status}] {check.name}")
        lines.extend(["", "## Unsupported or blocked checks", ""])
        if unsupported_checks:
            lines.extend(f"- {item}" for item in unsupported_checks)
        else:
            lines.append("- All catalog checks are supported in this deployment.")
        lines.extend(["", "## Findings", ""])
        if not findings:
            lines.append("No findings recorded for this scope.")
        for index, finding in enumerate(findings, start=1):
            layer_names = ", ".join(
                LAYER_LABELS.get(layer, layer) for layer in finding.affected_layers
            ) or "unclassified"
            lines.extend(
                [
                    f"### {index}. [{finding.severity.upper()}] {finding.title} (`{finding.rule_id}`)",
                    "",
                    f"- Finding ID: `{finding.finding_id}`",
                    f"- Repository: {finding.repository_full_name or 'unknown'}",
                    f"- Status / confidence: {finding.status} / {finding.confidence:.2f}",
                    f"- Category: {finding.category}",
                    f"- Affected layer(s): {layer_names}",
                    f"- Location: {finding.location or 'No source location recorded'}",
                    f"- Detection source: {finding.detection_source}",
                    f"- Description: {finding.description or '(none recorded)'}",
                    f"- Business impact: {finding.business_impact}",
                    "- False-positive considerations:",
                    *[
                        f"  - {item}"
                        for item in (finding.false_positive_considerations or ["None recorded"])
                    ],
                    f"- Evidence: `{finding.evidence}`"[:1500],
                    f"- Root cause: {finding.root_cause}",
                    "- Developer instructions:",
                    *[f"  - {item}" for item in finding.developer_instructions],
                    f"- Suggested fix: {finding.suggested_fix or 'No deterministic patch attached.'}",
                    f"- Validation status: {finding.validation_status}",
                    "",
                ]
            )
        lines.extend(
            [
                "## Validation status",
                "",
                f"- Sandbox available: {'yes' if validation.sandbox_available else 'no'}",
                f"- Sandbox note: {validation.sandbox_note}",
                f"- Static-only note: {validation.static_only_note}",
                f"- Proposed patches: {validation.patches_total} total, "
                f"{validation.patches_passed} passed, {validation.patches_blocked} blocked, "
                f"{validation.patches_pending} pending/partial",
                "",
                "## Recommendations",
                "",
                *[f"- {item}" for item in recommendations],
                "",
                "## Residual risks",
                "",
                *[f"- {item}" for item in residual_risks],
                "",
                "---",
                "Generated deterministically by AgentOPS from stored evidence. No source code was "
                "modified and no repository was pushed.",
                "",
            ]
        )
        return "\n".join(lines)
