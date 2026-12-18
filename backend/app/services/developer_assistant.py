"""Deterministic developer fix assistant for a single finding.

Nothing in this module talks to an LLM or touches the target repository. It
assembles a copyable developer prompt, layer-aware implementation guidance,
test cases and a regression-risk note strictly from the finding record, its
stored investigation(s) and any existing proposed patch.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.redaction import redact
from app.db.models.identity import User
from app.schemas.code_intelligence import (
    CodeInvestigationResponse,
    DeveloperPromptResponse,
    FindingDetail,
    PatchDetail,
)
from app.services.audit_taxonomy import LAYER_LABELS, business_impact, security_impact
from app.services.code_finding_service import CodeFindingService
from app.services.csp_analysis import csp_test_cases

_LAYER_GUIDANCE: dict[str, str] = {
    "frontend": (
        "For frontend/browser behaviour, change the component or client code in the frontend "
        "source and verify the browser-rendered result. Browser security headers (CSP, HSTS, "
        "cookie flags) are usually applied by the hosting/CDN or proxy configuration, not by "
        "backend framework code."
    ),
    "backend": (
        "For backend logic, change the server-side handler or service at the reported location, "
        "validate input at the trust boundary, and keep exception and log handling from exposing "
        "secrets or internals."
    ),
    "api": (
        "For API issues, enforce authentication, authorization and input validation in the route "
        "handler or middleware; return minimal responses and verify rate limiting and webhook "
        "signatures where applicable."
    ),
    "database": (
        "For database issues, replace string-built queries with parameterised queries or ORM "
        "bindings and verify access controls; never interpolate untrusted input into SQL."
    ),
    "deployment": (
        "For deployment issues, update the configuration owned by the layer that actually serves "
        "the response (for example vercel.json, reverse-proxy or CDN configuration), then "
        "redeploy and re-scan. Do not assume backend framework settings control a separately "
        "hosted frontend."
    ),
    "dependencies": (
        "For dependency and secret issues, upgrade to a fixed version with lockfile changes, or "
        "move the secret to secret configuration and rotate the exposed value."
    ),
}


def _verification_dict(finding: FindingDetail) -> dict | None:
    verification = getattr(finding, "source_verification", None)
    if verification is None:
        return None
    if hasattr(verification, "model_dump"):
        return verification.model_dump()
    if isinstance(verification, dict):
        return verification
    return None


def _location_for(finding: FindingDetail, investigation: CodeInvestigationResponse | None) -> str:
    verification = getattr(finding, "source_verification", None)
    if verification is not None and verification.file_path and verification.start_line:
        location = f"{verification.file_path}:{verification.start_line}"
        if verification.end_line and verification.end_line != verification.start_line:
            location += f"-{verification.end_line}"
        return location[:500]
    if finding.file_path:
        line = finding.start_line
        prefix = f"{finding.file_path}:{line}" if line else finding.file_path
        if line and finding.end_line and finding.end_line != line:
            prefix += f"-{finding.end_line}"
        return prefix
    if investigation is not None and investigation.where_exactly:
        return investigation.where_exactly
    evidence = finding.evidence or {}
    for key in ("url", "target", "website_url", "component", "endpoint"):
        value = evidence.get(key)
        if value:
            return str(value)[:500]
    return "No source location recorded"


def _latest_investigation(finding: FindingDetail) -> CodeInvestigationResponse | None:
    if not finding.investigations:
        return None
    return max(finding.investigations, key=lambda item: item.created_at)


def _test_cases(finding: FindingDetail, layers: list[str]) -> list[str]:
    rule = (finding.rule_id or "").upper()
    cases: list[str] = []
    if rule.startswith("WEBSITE-WEAK-CSP"):
        cases.extend(
            csp_test_cases(
                finding.evidence or {},
                _verification_dict(finding),
                rule_id=finding.rule_id,
            )
        )
    elif rule.startswith("WEBSITE-MISSING-CSP"):
        cases.extend(
            [
                "The deployed response for the target URL includes the intended "
                "Content-Security-Policy header.",
                "Key pages still render and function without new CSP violations after the change.",
                f"A fresh website audit no longer reports {finding.rule_id}.",
            ]
        )
    elif rule.startswith("WEBSITE-"):
        cases.extend(
            [
                "A direct response check on the deployed target shows the corrected "
                "header/redirect/TLS behaviour.",
                "Key pages and assets still load over HTTPS after the configuration change.",
                f"A fresh website audit no longer reports {finding.rule_id} and shows no new findings.",
            ]
        )
    elif "dependencies" in layers:
        cases.extend(
            [
                "A clean install from the updated lockfile succeeds.",
                "The dependency audit no longer reports the affected package/CVE.",
                "The relevant test suite passes with the upgraded dependency.",
            ]
        )
        if "secret" in (finding.title or "").lower() or "secret" in (finding.description or "").lower():
            cases.append("The exposed secret is removed from source and rotated in the provider.")
    elif "database" in layers:
        cases.extend(
            [
                "A regression test passes malicious input and proves it is treated as data, not SQL.",
                f"Re-running {finding.scanner} no longer reports {finding.rule_id}.",
                "Existing database behaviour remains unchanged for valid inputs.",
            ]
        )
    else:
        cases.extend(
            [
                "Add a focused regression test that fails before the change and passes after it.",
                "Run the relevant lint, type-check and unit test commands in an isolated environment.",
                f"Re-run {finding.scanner or 'the scanner'} and confirm {finding.rule_id} is no "
                "longer reported.",
            ]
        )
    return cases[:6]


def _regression_risk(finding: FindingDetail, layers: list[str]) -> str:
    high_risk_layers = {"database", "deployment"}
    high_risk_category = (finding.category or "").lower() in {
        "security",
        "dependencies",
    }
    if high_risk_layers & set(layers) or high_risk_category:
        return (
            "High: this change touches a security, deployment or data layer. Mistakes can break "
            "live flows or weaken controls; require a second developer approval, test in staging "
            "and keep the change minimal and reversible."
        )
    return (
        "Medium: a targeted code change can affect adjacent behaviour. Keep the diff small, "
        "add a regression test and obtain a second developer approval before merging."
    )


class DeveloperAssistantService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.findings = CodeFindingService(db)

    def generate(self, actor: User, finding_id: uuid.UUID) -> DeveloperPromptResponse:
        finding = self.findings.get_finding(actor, finding_id)
        layers = list(finding.affected_layers or [])
        investigation = _latest_investigation(finding)
        verification = getattr(finding, "source_verification", None)
        verification_data = _verification_dict(finding)
        location = _location_for(finding, investigation)
        location_verified = bool((finding.file_path or "").strip()) or verification is not None
        is_csp = (finding.rule_id or "").upper() == "WEBSITE-WEAK-CSP"

        recommended = ""
        if is_csp:
            recommended = self.findings._recommended_remediation(finding, verification_data)
        elif investigation is not None and investigation.recommended_remediation:
            recommended = investigation.recommended_remediation
        if not recommended:
            recommended = self.findings._recommended_remediation(finding, verification_data)
        recommended = redact(recommended).text[:4000]

        latest_patch = None
        if finding.patches:
            latest_patch = max(finding.patches, key=lambda item: item.created_at)
        patch_detail: PatchDetail | None = None
        suggested_patch: str | None = None
        if latest_patch is not None:
            try:
                patch_detail = self.findings.get_patch(actor, latest_patch.id)
                if (patch_detail.diff or "").strip():
                    suggested_patch = redact(patch_detail.diff).text[:20000]
            except Exception:  # pragma: no cover - patch detail is best effort
                patch_detail = None
        if suggested_patch is None and verification is not None:
            verified_diff = (getattr(verification, "suggested_diff", "") or "").strip()
            if verified_diff:
                # Suggested diff from human source verification; it is shown for
                # review only and is never applied or pushed automatically.
                suggested_patch = redact(verified_diff).text[:20000]

        root_cause = ""
        if investigation is not None and (not is_csp or investigation.analysis_mode == "live_ai"):
            root_cause = investigation.technical_root_cause or investigation.root_cause
        if not root_cause:
            root_cause = self.findings._deterministic_root_cause(finding, verification_data)
        root_cause = redact(root_cause).text[:4000]

        if investigation is not None and investigation.issue and not is_csp:
            issue = investigation.issue
        else:
            issue = finding.description or finding.title
        issue = redact(issue).text[:2000]

        explanation_parts: list[str] = []
        if investigation is not None:
            explanation_parts.append(
                f"Stored investigation ({investigation.analysis_mode}; provider "
                f"{investigation.provider}): {investigation.why_happening or investigation.reasoning}"
            )
            if investigation.where_exactly:
                explanation_parts.append(f"Reported component: {investigation.where_exactly}")
        else:
            explanation_parts.append(
                "No stored investigation exists yet. Use the reported evidence and location to "
                "confirm the issue, or run an investigation for a deeper analysis."
            )
        if verification is not None:
            explanation_parts.append(
                f"Human source verification confirms the responsible source location is {location}."
            )
            if verification.affected_directives:
                relaxed = verification.script_execution_relaxed
                relaxed_label = "yes" if relaxed is True else "no" if relaxed is False else "unknown"
                explanation_parts.append(
                    f"Verified affected directive(s): {', '.join(verification.affected_directives)}; "
                    f"script execution relaxed: {relaxed_label}."
                )
        for layer in layers[:3]:
            guidance = _LAYER_GUIDANCE.get(layer)
            if guidance:
                explanation_parts.append(f"{LAYER_LABELS.get(layer, layer)}: {guidance}")
        if not explanation_parts:
            explanation_parts.append(
                "Apply the smallest targeted fix at the reported location, add a regression test "
                "and re-run the scanner."
            )
        implementation = " ".join(explanation_parts)[:6000]

        validation_instructions = self.findings._validation_steps(
            finding,
            requires_manual=not location_verified,
            auto_safe=False,
            verification=verification_data,
        )
        if not settings.sandbox_available:
            validation_instructions.append(
                "Sandbox execution is not configured: tests cannot be executed by AgentOPS. "
                "Validation is static-only until an isolated runner is available."
            )

        analysis_mode = investigation.analysis_mode if investigation is not None else "deterministic"
        provider = investigation.provider if investigation is not None else "deterministic"
        ai_generated = bool(investigation.ai_generated) if investigation is not None else False
        model_name = investigation.model if investigation is not None else ""

        evidence = []
        if investigation is not None and investigation.supporting_evidence:
            evidence = list(investigation.supporting_evidence)
        if not evidence:
            evidence.append(
                f"Scanner {finding.scanner} reported {finding.rule_id} "
                f"(severity {finding.severity}, confidence {finding.confidence:.2f})."
            )
            if finding.file_path:
                evidence.append(f"Location: {location}")
            if finding.description:
                evidence.append(f"Description: {redact(finding.description).text[:500]}")
        if finding.snippet and location_verified:
            snippet = redact(finding.snippet).text[:500]
            evidence.append(f"Stored code snippet (redacted): {snippet}")
        elif finding.evidence:
            rendered = json.dumps(finding.evidence, sort_keys=True, default=str)
            evidence.append(f"Stored scanner metadata (redacted): {rendered[:500]}")
        if verification is not None:
            if not any(str(line).startswith("Source verification") for line in evidence):
                evidence.append(f"Source verification (human-confirmed): {location}")
            if verification.affected_directives:
                relaxed = verification.script_execution_relaxed
                relaxed_label = "yes" if relaxed is True else "no" if relaxed is False else "unknown"
                evidence.append(
                    "Verified CSP directive(s): "
                    f"{', '.join(verification.affected_directives)}; script execution relaxed: "
                    f"{relaxed_label}"
                )
            if verification.current_line and verification.recommended_line:
                evidence.append(
                    f"Verified change at {location}: `{verification.current_line}` -> "
                    f"`{verification.recommended_line}`"
                )

        impact = finding.business_impact or business_impact(
            scanner=finding.scanner,
            rule_id=finding.rule_id,
            category=finding.category,
            severity=finding.severity,
            layers=layers,
        )
        sec_impact = security_impact(
            scanner=finding.scanner,
            rule_id=finding.rule_id,
            category=finding.category,
            severity=finding.severity,
            layers=layers,
            evidence=finding.evidence or {},
            verification=verification_data,
        )
        layer_labels = ", ".join(LAYER_LABELS.get(layer, layer) for layer in layers) or "Unclassified"
        mode_line = (
            f"live_ai ({provider}/{model_name or 'unknown model'})"
            if analysis_mode == "live_ai"
            else f"deterministic ({provider}; no language model was called for the stored analysis)"
        )
        test_cases = _test_cases(finding, layers)
        if location_verified:
            finding_line = f"{location}: "
        else:
            finding_line = f"{location} (not a verified source location): "
        prompt_lines = [
            (
                "You are fixing a finding in repository "
                f"{finding.repository_full_name or 'the target repository'}."
            ),
            "",
            f"Finding ID: {finding.id}",
            f"Rule: {finding.rule_id} — {finding.title}",
            f"Severity: {finding.severity} | Confidence: {finding.confidence:.2f}",
            f"Category: {finding.category} | Affected layer(s): {layer_labels}",
            f"Analysis mode: {mode_line}",
            f"Location: {finding_line}{location}",
            "",
            "Evidence:",
            *[f"- {line}" for line in evidence[:6]],
            "",
            f"Issue: {issue}",
            f"Technical root cause: {root_cause}",
            f"Security impact: {sec_impact}",
            f"Business impact: {impact}",
            "",
            "Recommended solution:",
            recommended,
            "",
            "Implementation explanation:",
            implementation,
            "",
            "Constraints:",
            "- Make the smallest targeted change; do not refactor unrelated code.",
            "- Do not hardcode secrets or disable security controls to silence a scanner.",
            "- Do not push, merge or deploy automatically; prepare the change on an isolated "
            "branch for human review.",
            "- If the location is not verified, first locate the responsible code or "
            "configuration and confirm it before editing.",
            "",
            "Test cases to add or run:",
            *[f"- {case}" for case in test_cases],
            "",
            "Validation instructions:",
            *[f"- {step}" for step in validation_instructions],
        ]
        if suggested_patch:
            prompt_lines.extend(
                [
                    "",
                    f"Existing proposed patch ({patch_detail.title if patch_detail else 'patch'}):",
                    suggested_patch,
                ]
            )
        analysis_note = (
            "The explanation reuses the stored live-AI investigation output."
            if analysis_mode == "live_ai"
            else (
                "This guidance is deterministic and derived from stored evidence; no language "
                "model was called."
            )
        )
        prompt_lines.extend(
            [
                "",
                "Regression risk:",
                _regression_risk(finding, layers),
                "",
                f"Note: {analysis_note} AgentOPS never modifies the target repository automatically.",
            ]
        )
        developer_prompt = "\n".join(prompt_lines)[:18000]

        limitations: list[str] = [
            (
                "Deterministic guidance assembled from stored finding evidence; apply changes "
                "manually on an isolated branch for human review."
            ),
        ]
        if not location_verified:
            limitations.append(
                "No verified source file/line is stored for this finding; do not assume a "
                "source location until a developer confirms it."
            )
        if not suggested_patch:
            limitations.append(
                "No suggested patch is attached. Automated patch strategies exist only for "
                "F401 and eqeqeq rules; security, deployment and infrastructure fixes "
                "require manual authoring."
            )
        elif latest_patch is None and verification is not None:
            limitations.append(
                "The suggested patch comes from the recorded source verification and is not a "
                "stored patch proposal; review it and apply it manually on an isolated branch."
            )
        if not settings.sandbox_available:
            limitations.append(
                "No sandbox runner is configured, so validation is blocked/static-only and "
                "tests cannot be executed by AgentOPS."
            )
        if analysis_mode != "live_ai":
            limitations.append(
                "Analysis mode is deterministic (no LLM was called). Configure a live LLM "
                "provider and re-run the investigation if live AI analysis is required."
            )

        return DeveloperPromptResponse(
            finding_id=finding.id,
            rule_id=finding.rule_id,
            title=finding.title,
            severity=finding.severity,
            confidence=finding.confidence,
            category=finding.category,
            affected_layers=layers,
            primary_layer=finding.primary_layer or (layers[0] if layers else ""),
            analysis_mode=analysis_mode,
            provider=provider,
            ai_generated=ai_generated,
            recommended_solution=recommended,
            location_verified=location_verified,
            location=location,
            source_verification=verification,
            implementation_explanation=implementation,
            developer_prompt=developer_prompt,
            patch_available=suggested_patch is not None,
            suggested_patch=suggested_patch,
            patch_id=latest_patch.id if latest_patch is not None else None,
            test_cases=test_cases,
            validation_instructions=validation_instructions,
            regression_risk=_regression_risk(finding, layers),
            limitations=limitations,
        )
