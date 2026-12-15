"""Scanner output normalizers.

Each normalizer converts one tool's native JSON into ``NormalizedFinding``.
These functions are pure: no database, no network, no subprocess. That makes
them unit-testable with recorded payloads and keeps the ingestion path honest —
only payloads a scanner actually produced are ever stored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SEVERITIES = ("critical", "high", "medium", "low", "info")


@dataclass(slots=True)
class NormalizedFinding:
    scanner: str
    rule_id: str
    title: str
    description: str
    category: str = "quality"
    severity: str = "medium"
    confidence: float = 0.8
    file_path: str = ""
    start_line: int | None = None
    end_line: int | None = None
    snippet: str = ""
    evidence: dict = field(default_factory=dict)
    remediation_hint: str = ""

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            self.severity = "medium"
        self.confidence = min(max(self.confidence, 0.0), 1.0)
        self.file_path = self.file_path.replace("\\", "/").lstrip("./")[:500]
        self.rule_id = (self.rule_id or "unknown")[:160]
        self.title = (self.title or self.rule_id)[:255]
        self.snippet = self.snippet[:4000]


def _as_list(payload: Any) -> list[Any]:
    return payload if isinstance(payload, list) else []


def _clip(text: Any, limit: int = 4000) -> str:
    return str(text or "")[:limit]


def normalize_ruff(payload: Any) -> list[NormalizedFinding]:
    """Ruff ``--output-format=json``."""
    findings: list[NormalizedFinding] = []
    for item in _as_list(payload):
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or item.get("rule") or "ruff")
        location = item.get("location") or {}
        end = item.get("end_location") or {}
        # Ruff's own severity model: every diagnostic is an error or a warning.
        # F/E9 codes are the ones that break at runtime, so map them higher.
        severity = "high" if code.startswith(("F8", "F7", "F6", "E9")) else "medium"
        if code.startswith("RUF") or code.startswith("C4"):
            severity = "low"
        findings.append(
            NormalizedFinding(
                scanner="ruff",
                rule_id=code,
                title=f"{code}: {_clip(item.get('message'), 200)}",
                description=_clip(item.get("message")),
                category="lint",
                severity=severity,
                confidence=0.95,
                file_path=str(item.get("filename") or ""),
                start_line=int(location.get("row") or 0) or None,
                end_line=int(end.get("row") or 0) or None,
                evidence={
                    "column": location.get("column"),
                    "url": item.get("url"),
                    "fix_available": bool(item.get("fix")),
                },
                remediation_hint="Ruff offers an autofix." if item.get("fix") else "",
            )
        )
    return findings


def normalize_bandit(payload: Any) -> list[NormalizedFinding]:
    """Bandit ``-f json``. Never upgrades Bandit's confidence."""
    severity_map = {"HIGH": "high", "MEDIUM": "medium", "LOW": "low"}
    confidence_map = {"HIGH": 0.9, "MEDIUM": 0.65, "LOW": 0.4}
    findings: list[NormalizedFinding] = []
    results = payload.get("results", []) if isinstance(payload, dict) else []
    for item in _as_list(results):
        if not isinstance(item, dict):
            continue
        test_id = str(item.get("test_id") or "bandit")
        findings.append(
            NormalizedFinding(
                scanner="bandit",
                rule_id=test_id,
                title=f"{test_id}: {_clip(item.get('test_name') or 'security issue', 120)}",
                description=_clip(item.get("issue_text")),
                category="security",
                severity=severity_map.get(str(item.get("issue_severity", "")).upper(), "medium"),
                confidence=confidence_map.get(str(item.get("issue_confidence", "")).upper(), 0.6),
                file_path=str(item.get("filename") or ""),
                start_line=item.get("line_number"),
                end_line=item.get("line_number"),
                snippet=_clip(item.get("code")),
                evidence={
                    "more_info": item.get("more_info"),
                    "cwe": (item.get("issue_cwe") or {}).get("id")
                    if isinstance(item.get("issue_cwe"), dict)
                    else None,
                },
                remediation_hint="Review the flagged call and use a parameterised or safe API.",
            )
        )
    return findings


def normalize_eslint(payload: Any) -> list[NormalizedFinding]:
    """``eslint -f json``: one entry per file, messages nested."""
    findings: list[NormalizedFinding] = []
    for file_entry in _as_list(payload):
        if not isinstance(file_entry, dict):
            continue
        path = str(file_entry.get("filePath") or "")
        for message in _as_list(file_entry.get("messages")):
            if not isinstance(message, dict):
                continue
            rule = str(message.get("ruleId") or "eslint")
            severity = "high" if message.get("severity") == 2 else "low"
            findings.append(
                NormalizedFinding(
                    scanner="eslint",
                    rule_id=rule,
                    title=f"{rule}: {_clip(message.get('message'), 200)}",
                    description=_clip(message.get("message")),
                    category="lint",
                    severity=severity,
                    confidence=0.9,
                    file_path=path,
                    start_line=message.get("line"),
                    end_line=message.get("endLine") or message.get("line"),
                    evidence={"column": message.get("column"), "fatal": message.get("fatal", False)},
                )
            )
    return findings


def normalize_npm_audit(payload: Any) -> list[NormalizedFinding]:
    """``npm audit --json`` (npm 7+ ``vulnerabilities`` map)."""
    severity_map = {
        "critical": "critical",
        "high": "high",
        "moderate": "medium",
        "low": "low",
        "info": "info",
    }
    findings: list[NormalizedFinding] = []
    vulnerabilities = payload.get("vulnerabilities", {}) if isinstance(payload, dict) else {}
    if not isinstance(vulnerabilities, dict):
        return findings
    for name, item in vulnerabilities.items():
        if not isinstance(item, dict):
            continue
        via = item.get("via") or []
        advisories = [entry for entry in via if isinstance(entry, dict)]
        title = (
            f"{name}: {advisories[0].get('title')}"
            if advisories
            else f"{name}: known vulnerability"
        )
        findings.append(
            NormalizedFinding(
                scanner="npm-audit",
                rule_id=str((advisories[0].get("source") if advisories else None) or f"npm-{name}"),
                title=_clip(title, 255),
                description=_clip(", ".join(str(v) for v in via if isinstance(v, str)) or title),
                category="dependencies",
                severity=severity_map.get(str(item.get("severity")), "medium"),
                confidence=0.95,
                file_path="package-lock.json",
                evidence={
                    "package": name,
                    "range": item.get("range"),
                    "fix_available": item.get("fixAvailable"),
                    "cwe": [a.get("cwe") for a in advisories if a.get("cwe")],
                },
                remediation_hint="Upgrade the affected package to a patched version.",
            )
        )
    return findings


def normalize_sarif(payload: Any) -> list[NormalizedFinding]:
    """SARIF 2.1.0 — covers Checkstyle, SpotBugs, PMD and most modern tools."""
    severity_map = {"error": "high", "warning": "medium", "note": "low", "none": "info"}
    findings: list[NormalizedFinding] = []
    runs = payload.get("runs", []) if isinstance(payload, dict) else []
    for run in _as_list(runs):
        if not isinstance(run, dict):
            continue
        driver = ((run.get("tool") or {}).get("driver") or {}).get("name", "sarif")
        rules = {
            str(rule.get("id")): rule
            for rule in _as_list((run.get("tool") or {}).get("driver", {}).get("rules"))
            if isinstance(rule, dict)
        }
        for result in _as_list(run.get("results")):
            if not isinstance(result, dict):
                continue
            rule_id = str(result.get("ruleId") or "sarif")
            rule = rules.get(rule_id, {})
            location = ((result.get("locations") or [{}])[0] or {}).get("physicalLocation") or {}
            region = location.get("region") or {}
            level = str(result.get("level") or "warning")
            raw_snippet = region.get("snippet")
            snippet = raw_snippet.get("text") if isinstance(raw_snippet, dict) else ""
            findings.append(
                NormalizedFinding(
                    scanner=str(driver).lower().replace(" ", "-")[:60],
                    rule_id=rule_id,
                    title=f"{rule_id}: {_clip((result.get('message') or {}).get('text'), 200)}",
                    description=_clip((result.get("message") or {}).get("text")),
                    category=str((rule.get("properties") or {}).get("category") or "quality")[:60],
                    severity=severity_map.get(level, "medium"),
                    confidence=0.85,
                    file_path=str(
                        (location.get("artifactLocation") or {}).get("uri") or ""
                    ),
                    start_line=region.get("startLine"),
                    end_line=region.get("endLine"),
                    snippet=_clip(snippet),
                    evidence={"rule": rule.get("name"), "level": level},
                )
            )
    return findings


def normalize_pytest(payload: Any) -> list[NormalizedFinding]:
    """pytest JSON report (``pytest-json-report``): only failures become findings."""
    findings: list[NormalizedFinding] = []
    tests = payload.get("tests", []) if isinstance(payload, dict) else []
    for test in _as_list(tests):
        if not isinstance(test, dict) or test.get("outcome") != "failed":
            continue
        nodeid = str(test.get("nodeid") or "pytest")
        message = str((test.get("call") or {}).get("longrepr") or test.get("outcome"))
        findings.append(
            NormalizedFinding(
                scanner="pytest",
                rule_id=nodeid[:160],
                title=f"Failing test: {nodeid}"[:255],
                description=message[:4000],
                category="tests",
                severity="high",
                confidence=1.0,
                file_path=nodeid.split("::")[0],
                evidence={"duration": test.get("duration")},
            )
        )
    return findings


NORMALIZERS = {
    "ruff": normalize_ruff,
    "bandit": normalize_bandit,
    "eslint": normalize_eslint,
    "npm-audit": normalize_npm_audit,
    "sarif": normalize_sarif,
    "pytest": normalize_pytest,
}

# Tools whose output is XML/JUnit: the sandbox adapter converts them to SARIF
# before persistence. Claiming a normalizer here would imply parsing we do not do.
UNSUPPORTED_OUTPUTS = {
    "tsc": "text output is surfaced as a failed execution, not as findings",
    "vitest": "JUnit XML must be converted to SARIF by the sandbox adapter",
    "maven-test": "JUnit XML must be converted to SARIF by the sandbox adapter",
    "gradle-test": "JUnit XML must be converted to SARIF by the sandbox adapter",
    "pyright": "JSON output is not yet normalized",
    "pip-audit": "JSON output is not yet normalized",
}


def normalizer_for(scanner: str):
    """Return the normalizer for a scanner key.

    SARIF readers accept any tool that emits SARIF, so callers pass
    ``normalizer="sarif"`` explicitly instead of relying on the scanner key.
    """
    return NORMALIZERS.get(scanner)
