"""Audit module catalog with honest, deployment-aware check statuses.

The UI and the final report use this catalog to show which checks are
supported now, which require additional configuration (for example an isolated
sandbox runner) and which are not implemented at all. Nothing here claims a
capability the deployment does not have.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.core.config import settings
from app.schemas.code_intelligence import AuditCheck, AuditModule

CheckStatus = Literal["supported", "requires_configuration", "unsupported"]
ModuleStatus = Literal["supported", "partial", "requires_configuration", "unsupported"]

CheckKind = Literal["website", "sandbox", "manual"]


@dataclass(frozen=True)
class _CheckDef:
    key: str
    name: str
    mode: str
    kind: CheckKind
    note: str = ""


@dataclass(frozen=True)
class _ModuleDef:
    key: str
    name: str
    description: str
    layer: str
    checks: tuple[_CheckDef, ...]
    scanners: tuple[str, ...] = ()
    requirements: tuple[str, ...] = ()
    notes: str = ""


_MODULES: tuple[_ModuleDef, ...] = (
    _ModuleDef(
        key="frontend_security",
        name="Frontend Security & Quality",
        description=(
            "Deployed browser security headers, client-side responses, and frontend "
            "lint/type/test checks."
        ),
        layer="frontend",
        checks=(
            _CheckDef(
                "website_browser_checks",
                "Deployed browser security headers & frontend responses",
                "website_health",
                "website",
                "Requires an authorized website URL; bounded HTTP probes run in the scan worker.",
            ),
            _CheckDef(
                "frontend_lint_types",
                "Frontend lint and type checks (eslint, tsc)",
                "sandbox",
                "sandbox",
                "Requires an isolated sandbox runner; repository code is never executed on the API host.",
            ),
            _CheckDef(
                "frontend_component_tests",
                "Frontend component tests (vitest)",
                "sandbox",
                "sandbox",
                "Requires an isolated sandbox runner.",
            ),
        ),
        scanners=("eslint", "tsc", "vitest"),
        requirements=(
            "An authorized website URL registered on the repository for deployed browser checks.",
            "An isolated sandbox runner for eslint, tsc and vitest source checks.",
        ),
        notes=(
            "Website probes inspect what the deployed site actually returns; source-level "
            "lint/type/unit checks only run when the sandbox is configured."
        ),
    ),
    _ModuleDef(
        key="backend_security",
        name="Backend Security & Quality",
        description="Backend static analysis and test suites for Python and Java repositories.",
        layer="backend",
        checks=(
            _CheckDef(
                "backend_sast",
                "Backend static analysis (ruff, pyright, bandit; Java checkstyle/spotbugs/pmd)",
                "sandbox",
                "sandbox",
                "Requires an isolated sandbox runner.",
            ),
            _CheckDef(
                "backend_tests",
                "Backend test suites (pytest, maven-test, gradle-test)",
                "sandbox",
                "sandbox",
                "Requires an isolated sandbox runner.",
            ),
        ),
        scanners=(
            "ruff",
            "pyright",
            "bandit",
            "pytest",
            "checkstyle",
            "spotbugs",
            "pmd",
            "maven-test",
            "gradle-test",
        ),
        requirements=(
            "An isolated sandbox runner (SANDBOX_EXECUTION_ENABLED=true, SANDBOX_RUNNER_URL, "
            "SANDBOX_RUNNER_TOKEN).",
        ),
        notes=(
            "The API host never executes repository tooling; backend checks are blocked until "
            "an isolated runner is configured."
        ),
    ),
    _ModuleDef(
        key="api_security",
        name="API Security",
        description="API response exposure through website probes and API handler review by code scanners.",
        layer="api",
        checks=(
            _CheckDef(
                "website_api_probes",
                "Deployed API endpoint probes (HTML error responses, unexpected status)",
                "website_health",
                "website",
                "Requires an authorized website URL; only same-host discovered endpoints are probed.",
            ),
            _CheckDef(
                "api_source_patterns",
                "API route/handler source review through backend SAST scanners",
                "sandbox",
                "sandbox",
                "API handler files are surfaced by the backend/frontend scanners when the "
                "sandbox is configured.",
            ),
            _CheckDef(
                "api_auth_rate_limit_testing",
                "Live API authentication, access-control and rate-limit testing",
                "manual",
                "manual",
                "Not implemented. Active API exploitation is not performed; review manually or "
                "run an authorized API test plan.",
            ),
        ),
        requirements=(
            "An authorized website URL for deployed probes; an isolated sandbox runner for handler review.",
        ),
        notes=(
            "API code findings are classified under the API layer when they come from website API "
            "probes or route/handler source paths."
        ),
    ),
    _ModuleDef(
        key="database_security",
        name="Database Security",
        description="SQL injection indicators from static scanners plus manual database reviews.",
        layer="database",
        checks=(
            _CheckDef(
                "sql_injection_patterns",
                "SQL injection pattern checks (bandit B608, ruff S608, SpotBugs, PMD)",
                "sandbox",
                "sandbox",
                "Covered by scanners when an isolated sandbox runner is configured.",
            ),
            _CheckDef(
                "database_access_control_review",
                "Database access-control and privilege review",
                "manual",
                "manual",
                "Not implemented as an automated check.",
            ),
            _CheckDef(
                "database_configuration_review",
                "Database configuration and exposure review",
                "manual",
                "manual",
                "Not implemented as an automated check.",
            ),
        ),
        scanners=("bandit", "ruff", "spotbugs", "pmd"),
        requirements=("An isolated sandbox runner for SQL injection pattern checks.",),
        notes=(
            "Static SQL rules are heuristic; runtime database access control and configuration "
            "must be reviewed manually."
        ),
    ),
    _ModuleDef(
        key="deployment_configuration",
        name="Deployment & Configuration",
        description="HTTPS/TLS, security headers, CORS/CSP response checks and configuration review.",
        layer="deployment",
        checks=(
            _CheckDef(
                "website_headers_tls",
                "HTTPS/TLS and security header checks (HSTS, CSP, frame, nosniff, referrer, cookies)",
                "website_health",
                "website",
                "Requires an authorized website URL; probes run in the scan worker.",
            ),
            _CheckDef(
                "deployment_iac_scan",
                "Container, proxy, IaC and environment configuration scan",
                "manual",
                "manual",
                "Not implemented; review Dockerfile, vercel.json, nginx and environment config manually.",
            ),
        ),
        requirements=("An authorized website URL for deployed header/TLS checks.",),
        notes=(
            "Deployed header findings are classified to the deployment layer first because the "
            "hosting/CDN or proxy configuration usually controls the response."
        ),
    ),
    _ModuleDef(
        key="dependency_secret_analysis",
        name="Dependency & Secret Analysis",
        description="Dependency vulnerability audit and hardcoded secret pattern scanning.",
        layer="dependencies",
        checks=(
            _CheckDef(
                "dependency_audit",
                "Dependency vulnerability audit (pip-audit, npm-audit)",
                "sandbox",
                "sandbox",
                "Requires an isolated sandbox runner with package-registry access.",
            ),
            _CheckDef(
                "secret_pattern_scan",
                "Hardcoded secret pattern scan (bandit/ruff secret rules)",
                "sandbox",
                "sandbox",
                "Requires an isolated sandbox runner.",
            ),
        ),
        scanners=("pip-audit", "npm-audit", "bandit", "ruff"),
        requirements=(
            "An isolated sandbox runner; dependency audit additionally requires package-registry "
            "network access.",
        ),
        notes=(
            "Dependency findings are classified to the dependencies layer; secrets found in "
            "frontend or backend source keep their code layer as primary with dependencies added."
        ),
    ),
)

MODULE_KEYS: tuple[str, ...] = tuple(module.key for module in _MODULES)
_MODULE_BY_KEY: dict[str, _ModuleDef] = {module.key: module for module in _MODULES}


def _check_status(kind: CheckKind, *, sandbox: bool) -> CheckStatus:
    if kind == "website":
        return "supported"
    if kind == "sandbox":
        return "supported" if sandbox else "requires_configuration"
    return "unsupported"


def _module_status(checks: list[AuditCheck]) -> ModuleStatus:
    statuses = {check.status for check in checks}
    if statuses == {"supported"}:
        return "supported"
    if "supported" in statuses:
        return "partial"
    if "requires_configuration" in statuses:
        return "requires_configuration"
    return "unsupported"


def catalog() -> list[AuditModule]:
    sandbox = settings.sandbox_available
    modules: list[AuditModule] = []
    for module in _MODULES:
        checks = [
            AuditCheck(
                key=check.key,
                name=check.name,
                status=_check_status(check.kind, sandbox=sandbox),
                mode=check.mode,
                note=check.note,
            )
            for check in module.checks
        ]
        modules.append(
            AuditModule(
                key=module.key,
                name=module.name,
                description=module.description,
                layer=module.layer,
                status=_module_status(checks),
                checks=checks,
                scanners=list(module.scanners),
                requirements=list(module.requirements),
                notes=module.notes,
            )
        )
    return modules


def normalize_modules(keys: list[str] | None) -> list[str]:
    """Validate and de-duplicate module keys, preserving caller order."""
    if not keys:
        return []
    unknown = sorted({key for key in keys if key not in _MODULE_BY_KEY})
    if unknown:
        raise ValueError(f"Unknown audit modules: {', '.join(unknown)}")
    result: list[str] = []
    for key in keys:
        if key not in result:
            result.append(key)
    return result


def scanners_for_modules(keys: list[str]) -> set[str]:
    selected: set[str] = set()
    for key in keys:
        module = _MODULE_BY_KEY.get(key)
        if module is not None:
            selected.update(module.scanners)
    return selected


def module_label(key: str) -> str:
    module = _MODULE_BY_KEY.get(key)
    return module.name if module is not None else key
