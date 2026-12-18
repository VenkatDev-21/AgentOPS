"""Application-layer classification and evidence-derived insights for findings.

Every value produced here is derived deterministically from fields stored on a
finding (scanner, rule id, category, file path, title) or from its stored
evidence. Nothing is inferred from guesses about repository contents, and no
source location is ever invented.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import and_, false, func, not_, or_

from app.services.csp_analysis import csp_false_positive_notes, csp_impact_sentence

LAYERS: tuple[str, ...] = (
    "frontend",
    "backend",
    "api",
    "database",
    "deployment",
    "dependencies",
)

LAYER_LABELS: dict[str, str] = {
    "frontend": "Frontend",
    "backend": "Backend",
    "api": "API",
    "database": "Database",
    "deployment": "Deployment",
    "dependencies": "Dependencies",
}

PYTHON_JAVA_SCANNERS = frozenset(
    {
        "ruff",
        "pyright",
        "bandit",
        "pytest",
        "checkstyle",
        "spotbugs",
        "pmd",
        "maven-test",
        "gradle-test",
    }
)
JS_TS_SCANNERS = frozenset({"eslint", "tsc", "vitest"})
CODE_SCANNERS = PYTHON_JAVA_SCANNERS | JS_TS_SCANNERS
DEPENDENCY_SCANNERS = frozenset({"pip-audit", "npm-audit"})

_FRONTEND_EXTENSIONS = (".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss", ".html")
_FRONTEND_TOKENS = frozenset(
    {
        "frontend",
        "web",
        "client",
        "ui",
        "components",
        "pages",
        "hooks",
        "public",
        "static",
        "browser",
        "styles",
        "templates",
    }
)
_SERVER_TOKENS = frozenset(
    {
        "server",
        "backend",
        "api",
        "apis",
        "functions",
        "workers",
        "lambda",
        "middleware",
        "routes",
        "controllers",
        "prisma",
        "db",
        "database",
    }
)
_API_TOKENS = frozenset(
    {
        "api",
        "apis",
        "endpoint",
        "endpoints",
        "router",
        "routers",
        "route",
        "routes",
        "controller",
        "controllers",
        "handler",
        "handlers",
        "webhook",
        "webhooks",
        "views",
        "view",
        "viewsets",
        "resources",
        "rest",
        "graphql",
        "http",
    }
)
_DATABASE_TOKENS = frozenset(
    {
        "db",
        "database",
        "databases",
        "models",
        "model",
        "repositories",
        "repository",
        "dao",
        "orm",
        "migrations",
        "migration",
        "alembic",
        "sql",
        "queries",
        "query",
        "storage",
        "schema",
        "schemas",
        "prisma",
    }
)

_WEBSITE_FRONTEND_RULES = frozenset(
    {
        "WEBSITE-WEAK-CSP",
        "WEBSITE-MISSING-CSP",
        "WEBSITE-MISSING-FRAME-OPTIONS",
        "WEBSITE-MISSING-NOSNIFF",
        "WEBSITE-MISSING-REFERRER-POLICY",
        "WEBSITE-COOKIE-FLAGS",
        "WEBSITE-MIXED-CONTENT",
        "WEBSITE-CLIENT-ERROR",
        "WEBSITE-ASSET-FAILED",
        "WEBSITE-ASSET-LARGE",
        "WEBSITE-ASSET-NO-CACHE",
        "WEBSITE-BROKEN-LINK",
        "WEBSITE-LARGE-RESPONSE",
        "WEBSITE-SLOW-RESPONSE",
    }
)
_WEBSITE_API_RULES = frozenset({"WEBSITE-API-HTML-RESPONSE", "WEBSITE-API-UNEXPECTED"})
_SQL_RULE_TOKENS = ("SQL", "B608", "S608", "CWE-89", "SQL_INJECTION")
_SECRET_RULE_TOKENS = ("B105", "B106", "B107", "S105", "S106", "S107", "HARD_CODE", "HARDCODED")

_WEBSITE_SECURITY_IMPACT = {
    "WEBSITE-WEAK-CSP": (
        "A weak Content-Security-Policy increases the impact of Cross-Site Scripting (XSS) and "
        "content-injection flaws in browsers."
    ),
    "WEBSITE-MISSING-CSP": (
        "Without a Content-Security-Policy, browsers apply no restriction on script or resource "
        "origins, widening XSS impact."
    ),
    "WEBSITE-MISSING-HSTS": (
        "Without HSTS, browsers may first contact the site over plain HTTP, enabling "
        "traffic interception and downgrade attacks."
    ),
    "WEBSITE-NO-HTTPS": (
        "Serving the site without HTTPS exposes traffic to interception and tampering."
    ),
    "WEBSITE-TLS-UNREACHABLE": "TLS could not be verified, so transport integrity is unknown.",
    "WEBSITE-TLS-INVALID": "An invalid TLS certificate allows man-in-the-middle interception.",
    "WEBSITE-TLS-EXPIRED": "An expired TLS certificate breaks trust and trains users to bypass warnings.",
    "WEBSITE-TLS-EXPIRING": "An expiring TLS certificate risks an outage or certificate warning soon.",
    "WEBSITE-TLS-WEAK-PROTOCOL": (
        "A weak TLS protocol version exposes traffic to known cryptographic downgrade attacks."
    ),
    "WEBSITE-MISSING-FRAME-OPTIONS": (
        "Without frame protection, the site can be embedded in a hostile page and used for "
        "clickjacking."
    ),
    "WEBSITE-MISSING-NOSNIFF": (
        "Without X-Content-Type-Options: nosniff, browsers may MIME-sniff responses and execute "
        "them as a different type."
    ),
    "WEBSITE-MISSING-REFERRER-POLICY": (
        "Without a Referrer-Policy, full URLs (which may contain identifiers) can leak to "
        "third-party sites."
    ),
    "WEBSITE-COOKIE-FLAGS": (
        "Cookies without HttpOnly/Secure/SameSite flags are easier to steal through XSS or "
        "cross-site requests."
    ),
    "WEBSITE-MIXED-CONTENT": (
        "Loading active content over plain HTTP inside an HTTPS page allows that content to be "
        "intercepted and injected."
    ),
}


def _path_tokens(file_path: str) -> set[str]:
    lowered = (file_path or "").lower().replace("\\", "/")
    return {token for token in re.split(r"[^a-z0-9]+", lowered) if token}


def _is_frontend_path(file_path: str) -> bool:
    lowered = (file_path or "").lower()
    if lowered.endswith(_FRONTEND_EXTENSIONS):
        return True
    tokens = _path_tokens(file_path)
    return bool(tokens & _FRONTEND_TOKENS) and not bool(tokens & _SERVER_TOKENS)


def _is_sql_rule(rule: str, title: str, category: str) -> bool:
    upper_rule = rule.upper()
    if any(token in upper_rule for token in _SQL_RULE_TOKENS):
        return True
    lowered_title = (title or "").lower()
    if "sql injection" in lowered_title or "sql query" in lowered_title:
        return True
    return category == "database"


def _is_secret_rule(rule: str, title: str) -> bool:
    upper_rule = rule.upper()
    if any(token in upper_rule for token in _SECRET_RULE_TOKENS):
        return True
    lowered_title = (title or "").lower()
    if ("hardcoded" in lowered_title or "hard-coded" in lowered_title) and any(
        word in lowered_title
        for word in ("secret", "password", "credential", "api key", "token")
    ):
        return True
    return False


def classify_layers(
    *,
    scanner: str,
    rule_id: str,
    category: str,
    file_path: str = "",
    title: str = "",
) -> list[str]:
    """Return the affected application layers, primary first.

    Additional layers are only added when there is concrete evidence in the
    rule id, category or file path (for example a browser-security website rule
    also affecting the frontend layer).
    """
    scanner_key = (scanner or "").strip().lower()
    rule = (rule_id or "").strip().upper()
    category_key = (category or "").strip().lower()

    if (
        scanner_key in DEPENDENCY_SCANNERS
        or category_key == "dependencies"
        or rule.startswith(("CVE-", "GHSA-"))
    ):
        return ["dependencies"]
    if scanner_key == "website_health" or rule.startswith("WEBSITE-"):
        layers = ["deployment"]
        if rule in _WEBSITE_FRONTEND_RULES:
            layers.append("frontend")
        if rule in _WEBSITE_API_RULES:
            layers.append("api")
        return layers

    tokens = _path_tokens(file_path)
    if scanner_key in JS_TS_SCANNERS:
        base = "backend" if (tokens & _SERVER_TOKENS) else "frontend"
    elif scanner_key in PYTHON_JAVA_SCANNERS:
        base = "backend"
    elif _is_frontend_path(file_path):
        base = "frontend"
    else:
        base = "backend"

    layers = [base]
    if base == "backend":
        if tokens & _API_TOKENS:
            layers.append("api")
        if tokens & _DATABASE_TOKENS:
            layers.append("database")
    if "database" not in layers and _is_sql_rule(rule, title, category_key):
        layers.append("database")
    if "dependencies" not in layers and _is_secret_rule(rule, title):
        layers.append("dependencies")
    return layers


def layers_for_finding(finding: Any) -> list[str]:
    return classify_layers(
        scanner=getattr(finding, "scanner", "") or "",
        rule_id=getattr(finding, "rule_id", "") or "",
        category=getattr(finding, "category", "") or "",
        file_path=getattr(finding, "file_path", "") or "",
        title=getattr(finding, "title", "") or "",
    )


def layer_sql_condition(layer: str, model: Any) -> Any:
    """SQL filter approximating :func:`classify_layers` for one layer.

    Used only to narrow list queries; the per-finding classification remains
    the authoritative value shown to users.
    """
    normalized = (layer or "").strip().lower()
    scanner = func.lower(model.scanner)
    category = func.lower(model.category)
    rule = func.upper(model.rule_id)
    path = func.lower(model.file_path)
    title = func.lower(model.title)

    def path_like(tokens: frozenset[str]) -> list[Any]:
        return [path.like(f"%{token}%") for token in sorted(tokens)]

    if normalized == "dependencies":
        return or_(
            scanner.in_(sorted(DEPENDENCY_SCANNERS)),
            category == "dependencies",
            rule.like("CVE-%"),
            rule.like("GHSA-%"),
            *[rule.like(f"%{token}%") for token in _SECRET_RULE_TOKENS],
            and_(
                title.like("%hardcoded%"),
                or_(
                    title.like("%secret%"),
                    title.like("%password%"),
                    title.like("%credential%"),
                    title.like("%token%"),
                    title.like("%api key%"),
                ),
            ),
        )
    if normalized == "deployment":
        return or_(scanner == "website_health", rule.like("WEBSITE-%"))
    if normalized == "frontend":
        js_server = or_(*path_like(_SERVER_TOKENS))
        return or_(
            rule.in_(sorted(_WEBSITE_FRONTEND_RULES)),
            and_(scanner.in_(sorted(JS_TS_SCANNERS)), not_(js_server)),
        )
    if normalized == "api":
        return or_(
            rule.in_(sorted(_WEBSITE_API_RULES)),
            and_(
                scanner.in_(sorted(CODE_SCANNERS)),
                or_(*path_like(_API_TOKENS)),
            ),
        )
    if normalized == "database":
        return or_(
            and_(
                scanner.in_(sorted(CODE_SCANNERS)),
                or_(*path_like(_DATABASE_TOKENS)),
            ),
            *[rule.like(f"%{token}%") for token in _SQL_RULE_TOKENS],
            title.like("%sql injection%"),
            category == "database",
        )
    if normalized == "backend":
        return or_(
            scanner.in_(sorted(PYTHON_JAVA_SCANNERS)),
            and_(
                scanner.in_(sorted(JS_TS_SCANNERS)),
                or_(*path_like(_SERVER_TOKENS)),
            ),
        )
    return false()


def business_impact(
    *,
    scanner: str,
    rule_id: str,
    category: str,
    severity: str,
    layers: list[str] | None = None,
) -> str:
    """Severity-based business impact plus layer-specific context."""
    severity_key = (severity or "medium").lower()
    base = {
        "critical": (
            "Critical: if confirmed, this can cause material harm such as data exposure, "
            "financial loss or service outage and needs urgent remediation."
        ),
        "high": (
            "High: if confirmed, this could undermine security, correctness or availability "
            "and should be prioritised."
        ),
        "medium": (
            "Medium: if confirmed, this could degrade reliability or security posture and "
            "should be fixed in normal planning."
        ),
        "low": "Low: a minor quality or hygiene issue with limited direct impact.",
        "info": "Informational: no direct impact is expected; advisory only.",
        "informational": "Informational: no direct impact is expected; advisory only.",
    }.get(severity_key, "Medium: impact has not been established.")

    resolved_layers = layers or classify_layers(
        scanner=scanner, rule_id=rule_id, category=category
    )
    category_key = (category or "").lower()
    detail = ""
    if "deployment" in resolved_layers and (rule_id or "").upper().startswith("WEBSITE-"):
        detail = (
            " Website findings describe what the deployed edge actually returns to browsers, "
            "so weak headers or TLS settings directly affect every visitor."
        )
    elif category_key == "security" or "database" in resolved_layers or "api" in resolved_layers:
        detail = " Security findings can expose credentials, tenant data or privileged operations."
    elif category_key == "dependencies" or "dependencies" in resolved_layers:
        detail = (
            " Vulnerable dependencies can be exploited by anyone who can reach the "
            "affected component, and embedded secrets can be used directly."
        )
    elif category_key == "tests":
        detail = " A failing test can indicate a regression in delivered behaviour."
    return (
        base
        + detail
        + " This is a hypothesis derived from scanner severity and category; confirm with the owner."
    )[:2000]


def security_impact(
    *,
    scanner: str,
    rule_id: str,
    category: str,
    severity: str,
    layers: list[str] | None = None,
    evidence: dict | None = None,
    verification: dict | None = None,
) -> str:
    rule = (rule_id or "").upper()
    resolved_layers = layers or classify_layers(
        scanner=scanner, rule_id=rule_id, category=category
    )
    if "deployment" in resolved_layers and rule == "WEBSITE-WEAK-CSP":
        impact = csp_impact_sentence(evidence, verification)
    elif "deployment" in resolved_layers and rule.startswith("WEBSITE-"):
        impact = _WEBSITE_SECURITY_IMPACT.get(
            rule,
            "Weak transport or response configuration can expose visitors to interception, "
            "content injection or information disclosure.",
        )
    elif "dependencies" in resolved_layers or (category or "").lower() == "dependencies":
        if scanner.strip().lower() in {"bandit", "ruff"} and _is_secret_rule(rule, ""):
            impact = "Embedded credentials in source can be read by anyone with repository access."
        else:
            impact = (
                "A vulnerable or exposed dependency can be exploited by anyone able to reach "
                "the application or its supply chain."
            )
    elif "database" in resolved_layers:
        impact = (
            "Unsafe database access can lead to SQL injection, unauthorized data access or "
            "sensitive data exposure."
        )
    elif "api" in resolved_layers:
        impact = (
            "Insufficient API controls can allow unauthorized access, abuse or data exposure."
        )
    elif "frontend" in resolved_layers:
        impact = (
            "Client-side weaknesses can lead to XSS, exposed browser secrets or broken UI "
            "behaviour for users."
        )
    else:
        impact = (
            "Server-side weaknesses can compromise authentication, authorization, business "
            "logic or sensitive data handling."
        )
    return f"Rated {(severity or 'medium').lower()}: {impact}"[:2000]


def false_positive_considerations(
    *,
    scanner: str,
    rule_id: str,
    category: str,
    file_path: str,
    severity: str,
    evidence: dict | None,
    is_demo: bool = False,
    verification: dict | None = None,
) -> list[str]:
    considerations: list[str] = []
    scanner_key = (scanner or "").lower()
    rule = (rule_id or "").upper()
    category_key = (category or "").lower()
    severity_key = (severity or "").lower()

    if is_demo:
        considerations.append(
            "This finding came from a synthetic demo fixture and does not describe real "
            "repository code."
        )
    if scanner_key == "website_health" or rule.startswith("WEBSITE-"):
        considerations.append(
            "Header and cookie findings depend on the hosting/CDN layer; verify the response "
            "actually served to browsers before changing application code."
        )
        if rule == "WEBSITE-WEAK-CSP":
            considerations.extend(csp_false_positive_notes(evidence, verification))
            considerations.append(
                "Cross-check the deployed response with the configuration file owned by the "
                "platform that serves the page (for example vercel.json or reverse-proxy config)."
            )
        elif rule == "WEBSITE-MISSING-CSP":
            considerations.append(
                "The CSP header may be added by a hosting/CDN or proxy layer that was not part of "
                "the probe; confirm the deployed response for HTML routes only."
            )
            considerations.append(
                "Cross-check the deployed response with the configuration file owned by the "
                "platform that serves the page (for example vercel.json or reverse-proxy config)."
            )
    if not (file_path or "").strip() and not rule.startswith("WEBSITE-"):
        considerations.append(
            "No file location was recorded by the scanner, so the exact source location still "
            "needs manual confirmation."
        )
    if category_key == "security" and scanner_key in CODE_SCANNERS:
        considerations.append(
            "Static analysis rules can flag sanitised, test-only or unreachable code; verify "
            "the data flow reaches a trust boundary."
        )
    if severity_key in {"low", "info", "informational"}:
        considerations.append(
            "Low-severity hygiene issues may be accepted as risk by the owning team."
        )
    if not considerations:
        considerations.append(
            "No specific false-positive indicators were recorded; validate against the stored "
            "evidence before dismissing."
        )
    return considerations[:5]


def detection_source(
    *,
    scanner: str,
    rule_id: str,
    execution_mode: str | None = None,
    is_demo: bool = False,
) -> str:
    scanner_key = (scanner or "").lower()
    rule = (rule_id or "").upper()
    mode = (execution_mode or "").lower()
    if is_demo or mode == "demo_fixture":
        return "Demo fixture replay (synthetic scanner output; not a real scan)"
    if (
        scanner_key == "website_health"
        or rule.startswith("WEBSITE-")
        or mode == "website_health"
    ):
        return (
            "Website audit: bounded HTTP probes against the authorized website URL "
            "(executed by the scan worker)"
        )
    return f"Scanner output from '{scanner or 'unknown'}'"
