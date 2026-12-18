"""Guided audit workflow tests: modules, website scans, prompts and reports.

These tests exercise the API-driven workflow end to end with the deterministic
provider configured in ``conftest``. They assert that nothing is fabricated:
blocked scans stay blocked, unsupported checks are labelled, source locations
are only reported when stored evidence exists, and the final report states its
validation and sandbox limitations explicitly.
"""

from __future__ import annotations

import socket
import uuid
from types import SimpleNamespace

import httpx

from app.core import ssrf
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.models.enums import RoleName
from app.db.models.identity import Organization, Role, User
from app.db.session import SessionLocal
from app.services import website_audit
from app.services.audit_modules import MODULE_KEYS, catalog
from app.services.audit_taxonomy import classify_layers
from app.services.website_audit import TLSProbe
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login

EXAMPLE_HOST = "app.example.test"
EXAMPLE_SITE = f"https://{EXAMPLE_HOST}"
PAGE = "<!doctype html><html><head></head><body><p>Example App</p></body></html>"

WEAK_CSP_HEADERS = {
    "content-type": "text/html; charset=utf-8",
    "content-security-policy": "default-src 'self'; script-src 'self' 'unsafe-inline'",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "strict-transport-security": "max-age=31536000",
}

CSP_HEADER = (
    "default-src 'self'; base-uri 'self'; object-src 'none'; "
    "script-src 'self' https://www.googletagmanager.com; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https://www.google-analytics.com https://*.google-analytics.com; "
    "font-src 'self'; "
    "connect-src 'self' https://www.google-analytics.com https://*.google-analytics.com "
    "https://*.analytics.google.com https://www.googletagmanager.com; "
    "form-action 'self'; frame-ancestors 'none'"
)

STRICT_CSP_HEADERS = {
    "content-type": "text/html; charset=utf-8",
    "content-security-policy": CSP_HEADER,
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "strict-transport-security": "max-age=63072000; includeSubDomains; preload",
}

VERIFIED_COMMIT = "4eea52916c545cda04aadd7baff0a0e2ba79e756"
CURRENT_LINE = f'"value": "{CSP_HEADER}"'
RECOMMENDED_LINE = CURRENT_LINE.replace(
    "style-src 'self' 'unsafe-inline'", "style-src 'self'"
)
SUGGESTED_DIFF = (
    "diff --git a/web/vercel.json b/web/vercel.json\n"
    "--- a/web/vercel.json\n"
    "+++ b/web/vercel.json\n"
    "@@ -37,7 +37,7 @@\n"
    "         {\n"
    '           "key": "Content-Security-Policy",\n'
    f"-          {CURRENT_LINE}\n"
    f"+          {RECOMMENDED_LINE}\n"
    "         },\n"
)


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _create_repo(
    client,
    headers,
    *,
    full_name: str = "acme/sample-app",
    website_url: str | None = None,
    website_authorized: bool = False,
    **overrides,
) -> dict:
    payload: dict = {
        "full_name": full_name,
        "description": "Guided audit workflow test repository",
        "default_branch": "main",
        "language": "python",
        "is_private": False,
        **overrides,
    }
    if website_url is not None:
        payload["website_url"] = website_url
    if website_authorized:
        payload["website_authorized"] = True
    response = client.post("/api/v1/code/repositories", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _other_org_headers(db) -> dict[str, str]:
    organization = Organization(name="Other tenant", slug=f"other-{uuid.uuid4().hex[:8]}")
    db.add(organization)
    db.flush()
    user = User(
        organization_id=organization.id,
        email=f"admin@{organization.slug}.test",
        full_name="Other Admin",
        password_hash=hash_password("Other@12345"),
        is_active=True,
        roles=[db.query(Role).filter_by(name=RoleName.ADMIN).one()],
    )
    db.add(user)
    db.commit()
    token, _ = create_access_token(
        user_id=user.id,
        organization_id=organization.id,
        roles=[RoleName.ADMIN],
        token_version=user.token_version,
    )
    return auth_header(token)


def _drain_worker() -> None:
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass


def _install_website_probe(monkeypatch, headers: dict[str, str], page: str = PAGE) -> None:
    """Route website-audit probes to a mock transport with offline DNS resolution."""

    # The SSRF check resolves the target host; keep that deterministic and offline.
    monkeypatch.setattr(
        ssrf,
        "socket",
        SimpleNamespace(
            gaierror=socket.gaierror,
            getaddrinfo=lambda host, port, *args, **kwargs: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))
            ],
        ),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=headers, text=page, request=request)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        website_audit,
        "_client_factory",
        lambda **kwargs: httpx.Client(transport=transport, **kwargs),
    )
    monkeypatch.setattr(
        website_audit,
        "probe_tls",
        lambda host, port, timeout: TLSProbe(
            ok=True,
            protocol="TLSv1.3",
            cipher="TLS_AES_256_GCM_SHA384",
            not_after="Mar 15 12:00:00 2027 GMT",
            days_remaining=90,
        ),
    )


def test_audit_modules_catalog_is_honest(client, demo_accounts):
    assert client.get("/api/v1/code/audit-modules").status_code == 401
    engineer = _headers(client, demo_accounts, "engineer")
    response = client.get("/api/v1/code/audit-modules", headers=engineer)
    assert response.status_code == 200, response.text
    modules = response.json()

    expected_keys = [
        "frontend_security",
        "backend_security",
        "api_security",
        "database_security",
        "deployment_configuration",
        "dependency_secret_analysis",
    ]
    assert [module["key"] for module in modules] == expected_keys
    assert tuple(expected_keys) == MODULE_KEYS
    assert [module.key for module in catalog()] == expected_keys

    by_key = {module["key"]: module for module in modules}
    sandbox = settings.sandbox_available
    for module in modules:
        for check in module["checks"]:
            assert check["status"] in {"supported", "requires_configuration", "unsupported"}
            if check["mode"] == "sandbox":
                expected = "supported" if sandbox else "requires_configuration"
                assert check["status"] == expected
            if check["mode"] == "manual":
                assert check["status"] == "unsupported"
        # No module may claim full support while one of its checks is blocked.
        if any(check["status"] != "supported" for check in module["checks"]):
            assert module["status"] != "supported"

    deployment = by_key["deployment_configuration"]
    assert deployment["layer"] == "deployment"
    checks = {check["key"]: check for check in deployment["checks"]}
    assert checks["website_headers_tls"]["status"] == "supported"
    assert checks["website_headers_tls"]["mode"] == "website_health"
    assert checks["deployment_iac_scan"]["status"] == "unsupported"
    assert checks["deployment_iac_scan"]["mode"] == "manual"
    assert not sandbox  # tests do not configure a sandbox runner
    assert by_key["backend_security"]["status"] == "requires_configuration"
    assert "isolated" in " ".join(by_key["backend_security"]["requirements"]).lower()


def test_website_connection_test_validates_without_network_io(client, demo_accounts):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")

    # Registering website targets is connection/policy configuration: admin only.
    forbidden = client.post(
        "/api/v1/code/website-test",
        json={"url": EXAMPLE_SITE, "authorized": True},
        headers=engineer,
    )
    assert forbidden.status_code == 403

    passed = client.post(
        "/api/v1/code/website-test",
        json={"url": EXAMPLE_SITE, "authorized": True},
        headers=admin,
    )
    assert passed.status_code == 200, passed.text
    body = passed.json()
    assert body["valid"] is True
    assert body["normalized_url"] == f"{EXAMPLE_SITE}/"
    assert body["host"] == EXAMPLE_HOST
    assert body["authorization_confirmed"] is True
    assert body["connection_test"] == "passed_validation"
    assert body["reachability"] == "not_probed"
    assert body["eligible_for_website_audit"] is True
    assert body["limitations"]
    assert "no outbound request was made" in body["note"].lower()

    unconfirmed = client.post(
        "/api/v1/code/website-test",
        json={"url": EXAMPLE_SITE, "authorized": False},
        headers=admin,
    ).json()
    assert unconfirmed["valid"] is True
    assert unconfirmed["authorization_confirmed"] is False
    assert unconfirmed["eligible_for_website_audit"] is False
    assert unconfirmed["connection_test"] == "passed_validation"

    for unsafe in ("http://127.0.0.1:8000", "http://169.254.169.254/latest/meta-data", "ftp://x.test"):
        rejected = client.post(
            "/api/v1/code/website-test",
            json={"url": unsafe, "authorized": True},
            headers=admin,
        )
        assert rejected.status_code == 200, rejected.text
        rejected_body = rejected.json()
        assert rejected_body["valid"] is False
        assert rejected_body["connection_test"] == "failed"
        assert rejected_body["eligible_for_website_audit"] is False
        assert rejected_body["error"]
        assert "No outbound request was made" in rejected_body["note"]


def test_layer_classification_distinguishes_frontend_backend_api_database():
    website = classify_layers(
        scanner="website_health",
        rule_id="WEBSITE-WEAK-CSP",
        category="security_headers",
    )
    assert website == ["deployment", "frontend"]

    api_handler = classify_layers(
        scanner="bandit",
        rule_id="B608",
        category="security",
        file_path="backend/api/routes/orders.py",
        title="Possible SQL injection",
    )
    assert api_handler[0] == "backend"
    assert {"api", "database"} <= set(api_handler)

    component = classify_layers(
        scanner="eslint",
        rule_id="react/no-danger",
        category="security",
        file_path="frontend/src/components/Banner.tsx",
    )
    assert component == ["frontend"]

    generic = classify_layers(
        scanner="custom-check",
        rule_id="CUSTOM-001",
        category="quality",
        file_path="server/orders.py",
    )
    assert generic == ["backend"]

    secret = classify_layers(
        scanner="bandit",
        rule_id="B105",
        category="security",
        file_path="backend/config.py",
        title="Hardcoded password string",
    )
    assert secret[0] == "backend"
    assert "dependencies" in secret


def test_developer_prompt_uses_verified_location_and_stays_deterministic(client, demo_accounts):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(client, admin, is_demo=True)
    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "demo_fixture"},
        headers=admin,
    )
    assert trigger.status_code == 202, trigger.text
    _drain_worker()

    findings = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"], "page_size": 50},
        headers=engineer,
    ).json()["items"]
    finding = next(item for item in findings if item["rule_id"] == "F401")

    response = client.post(
        f"/api/v1/code/findings/{finding['id']}/developer-prompt", headers=engineer
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["finding_id"] == finding["id"]
    assert body["rule_id"] == "F401"
    assert body["affected_layers"] == ["backend"]
    assert body["primary_layer"] == "backend"
    assert body["analysis_mode"] == "deterministic"
    assert body["provider"] == "deterministic"
    assert body["ai_generated"] is False
    assert body["location_verified"] is True
    assert body["location"] == f"{finding['file_path']}:{finding['start_line']}"
    assert body["recommended_solution"]
    assert body["test_cases"]
    assert any("Sandbox execution is not configured" in step for step in body["validation_instructions"])
    assert "no language model was called" in body["developer_prompt"]
    assert "AgentOPS never modifies the target repository automatically" in body["developer_prompt"]
    assert "not a verified source location" not in body["developer_prompt"]
    assert "Affected layer(s): Backend" in body["developer_prompt"]
    assert any("deterministic" in item for item in body["limitations"])
    assert any("No sandbox runner is configured" in item for item in body["limitations"])


def test_website_weak_csp_is_classified_to_deployment_and_frontend(
    client, demo_accounts, monkeypatch
):
    monkeypatch.setattr(settings, "website_scan_allowed_hosts", [EXAMPLE_HOST])
    _install_website_probe(monkeypatch, WEAK_CSP_HEADERS)

    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(
        client,
        admin,
        full_name="acme/web-app",
        website_url=EXAMPLE_SITE,
        website_authorized=True,
    )
    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "website_health", "modules": ["frontend_security", "deployment_configuration"]},
        headers=admin,
    )
    assert trigger.status_code == 202, trigger.text
    job = trigger.json()["job"]
    assert job["status"] == "queued"
    assert job["requested_scanners"] == ["website_health"]
    assert job["summary"]["audit_modules"] == ["frontend_security", "deployment_configuration"]

    _drain_worker()

    scan = client.get(f"/api/v1/code/scans/{job['id']}", headers=admin).json()
    assert scan["status"] == "succeeded"
    assert scan["blocked_checks"] == []
    assert scan["checks_completed"] >= 1

    items = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"], "page_size": 100},
        headers=engineer,
    ).json()["items"]
    csp = next(item for item in items if item["rule_id"] == "WEBSITE-WEAK-CSP")
    assert csp["severity"] == "high"
    assert csp["title"] == "Content-Security-Policy allows unsafe script execution"
    assert csp["status"] == "open"
    assert csp["affected_layers"] == ["deployment", "frontend"]
    assert csp["primary_layer"] == "deployment"
    assert csp["file_path"] == ""
    assert csp["start_line"] is None
    assert csp["detection_source"].startswith("Website audit")
    assert "Website findings describe what the deployed edge actually returns" in (
        csp["business_impact"]
    )
    considerations = " ".join(csp["false_positive_considerations"])
    assert "hosting/CDN layer" in considerations
    assert "vercel.json" in considerations

    detail = client.get(f"/api/v1/code/findings/{csp['id']}", headers=engineer).json()
    assert "script-src" in detail["description"]
    assert "script-injection" in detail["description"]
    assert detail["evidence"]["url"] == f"{EXAMPLE_SITE}/"
    assert detail["evidence"]["weak_directives"] == ["'unsafe-inline'"]
    assert detail["evidence"]["affected_directives"] == ["script-src"]
    assert detail["evidence"]["script_execution_relaxed"] is True
    assert detail["evidence"]["style_execution_relaxed"] is False
    assert detail["evidence"]["header_value_stored"] is False
    assert detail["evidence"]["unsafe_directives"] == [
        {
            "directive": "script-src",
            "token": "'unsafe-inline'",
            "context": "script",
            "explicit": True,
            "mitigated": False,
            "affects_scripts": True,
            "affects_styles": False,
        }
    ]
    assert "googletagmanager" not in str(detail["evidence"])
    assert detail["snippet"] == ""

    for layer in ("deployment", "frontend"):
        filtered = client.get(
            "/api/v1/code/findings",
            params={"repository_id": repository["id"], "layer": layer},
            headers=engineer,
        ).json()["items"]
        assert any(item["rule_id"] == "WEBSITE-WEAK-CSP" for item in filtered)
    excluded = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"], "layer": "database"},
        headers=engineer,
    ).json()["items"]
    assert all(item["rule_id"] != "WEBSITE-WEAK-CSP" for item in excluded)

    prompt = client.post(
        f"/api/v1/code/findings/{csp['id']}/developer-prompt", headers=engineer
    ).json()
    assert prompt["location_verified"] is False
    assert prompt["location"] == f"{EXAMPLE_SITE}/"
    assert prompt["affected_layers"] == ["deployment", "frontend"]
    assert "not a verified source location" in prompt["developer_prompt"]
    assert "Do not assume backend framework settings control a separately hosted frontend" in (
        prompt["developer_prompt"]
    )
    assert "vercel.json" in prompt["developer_prompt"]
    assert any(
        "No verified source file/line is stored" in item for item in prompt["limitations"]
    )
    assert any("A fresh website audit no longer reports WEBSITE-WEAK-CSP" in c for c in prompt["test_cases"])
    assert any(
        "The deployed script-src no longer contains 'unsafe-inline' or 'unsafe-eval'" in c
        for c in prompt["test_cases"]
    )

    # Prompt generation and the report must not auto-close or downgrade the finding.
    report = client.get(
        "/api/v1/code/reports/audit",
        params={"repository_id": repository["id"]},
        headers=engineer,
    )
    assert report.status_code == 200, report.text
    still_open = client.get(f"/api/v1/code/findings/{csp['id']}", headers=engineer).json()
    assert still_open["status"] == "open"
    assert still_open["severity"] == "high"


def test_style_only_csp_source_verification_flow(client, demo_accounts, monkeypatch, db):
    """Style-src-only 'unsafe-inline' is low severity, is explained as a CSS
    hardening gap, and becomes actionable only after a human records the
    verified source location. Nothing alters the finding's severity or closes
    it automatically."""
    monkeypatch.setattr(settings, "website_scan_allowed_hosts", [EXAMPLE_HOST])
    _install_website_probe(monkeypatch, STRICT_CSP_HEADERS)

    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(
        client,
        admin,
        full_name="acme/web-app",
        website_url=EXAMPLE_SITE,
        website_authorized=True,
    )
    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "website_health", "modules": ["frontend_security", "deployment_configuration"]},
        headers=admin,
    )
    assert trigger.status_code == 202, trigger.text
    _drain_worker()
    scan = client.get(f"/api/v1/code/scans/{trigger.json()['job']['id']}", headers=admin).json()
    assert scan["status"] == "succeeded", scan

    items = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"], "page_size": 100},
        headers=engineer,
    ).json()["items"]
    csp_items = [item for item in items if item["rule_id"] == "WEBSITE-WEAK-CSP"]
    assert len(csp_items) == 1
    csp = csp_items[0]
    assert csp["severity"] == "low"
    assert csp["title"] == "Content-Security-Policy allows unsafe inline styles"
    assert csp["file_path"] == ""
    assert csp["affected_layers"] == ["deployment", "frontend"]

    detail = client.get(f"/api/v1/code/findings/{csp['id']}", headers=engineer).json()
    assert "style-src" in detail["description"]
    assert "style-only relaxation" in detail["description"]
    assert "weakens script-injection protection" not in detail["description"]
    evidence = detail["evidence"]
    assert evidence["affected_directives"] == ["style-src"]
    assert evidence["script_execution_relaxed"] is False
    assert evidence["style_execution_relaxed"] is True
    assert evidence["header_value_stored"] is False
    assert "googletagmanager" not in str(evidence)
    assert evidence["directives_present"][:3] == ["default-src", "base-uri", "object-src"]
    assert detail["source_verification"] is None

    payload = {
        "file_path": "web/vercel.json",
        "start_line": 40,
        "commit_sha": VERIFIED_COMMIT,
        "repository_url": "https://github.com/acme/web-app",
        "affected_directives": ["style-src"],
        "token": "'unsafe-inline'",
        "script_execution_relaxed": False,
        "verification_method": (
            "Read-only inspection of the public repository copy and the deployed "
            "response header; web/vercel.json line 40 matches the deployed value."
        ),
        "notes": (
            "Only style-src contains 'unsafe-inline'. script-src is 'self' plus the "
            "Google Tag Manager host, so script execution remains strict."
        ),
        "current_line": CURRENT_LINE,
        "recommended_line": RECOMMENDED_LINE,
        "suggested_diff": SUGGESTED_DIFF,
    }
    anonymous = client.post(
        f"/api/v1/code/findings/{csp['id']}/source-verification",
        json=payload,
    )
    assert anonymous.status_code == 401

    other_org = _other_org_headers(db)
    isolated = client.post(
        f"/api/v1/code/findings/{csp['id']}/source-verification",
        json=payload,
        headers=other_org,
    )
    assert isolated.status_code == 404

    for overrides in (
        {"file_path": "/etc/passwd"},
        {"file_path": "../web/vercel.json"},
        {"file_path": ""},
        {"token": "totally-not-a-token"},
        {"commit_sha": "not-a-sha"},
        {"affected_directives": ["style-src", "not a directive!"]},
        {"start_line": 0},
    ):
        bad = client.post(
            f"/api/v1/code/findings/{csp['id']}/source-verification",
            json={**payload, **overrides},
            headers=admin,
        )
        assert bad.status_code == 422, (overrides, bad.text)

    verified = client.post(
        f"/api/v1/code/findings/{csp['id']}/source-verification",
        json=payload,
        headers=admin,
    )
    assert verified.status_code == 201, verified.text
    body = verified.json()
    assert body["verified"] is True
    assert body["file_path"] == "web/vercel.json"
    assert body["start_line"] == 40
    assert body["commit_sha"] == VERIFIED_COMMIT
    assert body["repository_url"] == "https://github.com/acme/web-app"
    assert body["affected_directives"] == ["style-src"]
    assert body["token"] == "'unsafe-inline'"
    assert body["script_execution_relaxed"] is False
    assert body["verified_by"]["email"] == demo_accounts["admin"]["email"]
    assert body["verified_at"]
    assert body["event_id"]

    detail = client.get(f"/api/v1/code/findings/{csp['id']}", headers=engineer).json()
    # Recording verification never changes status or severity.
    assert detail["status"] == "open"
    assert detail["severity"] == "low"
    assert detail["source_verification"]["file_path"] == "web/vercel.json"
    assert detail["source_verification"]["start_line"] == 40
    assert any(event["event_type"] == "source_verification" for event in detail["events"])
    notes = " ".join(detail["false_positive_considerations"])
    assert "only in style-src" in notes
    assert "web/vercel.json:40" in notes
    assert "googletagmanager" not in str(detail["evidence"])

    prompt = client.post(
        f"/api/v1/code/findings/{csp['id']}/developer-prompt", headers=engineer
    ).json()
    assert prompt["location_verified"] is True
    assert prompt["location"] == "web/vercel.json:40"
    assert prompt["source_verification"]["file_path"] == "web/vercel.json"
    assert prompt["patch_available"] is True
    assert prompt["patch_id"] is None
    assert prompt["suggested_patch"].startswith("diff --git a/web/vercel.json b/web/vercel.json")
    assert RECOMMENDED_LINE in prompt["suggested_patch"]
    assert "Style-only CSP hardening gap" in prompt["recommended_solution"]
    assert "web/vercel.json:40" in prompt["recommended_solution"]
    assert "script-src remains strict" in prompt["recommended_solution"]
    assert any(
        "keeps style-src free of 'unsafe-inline'" in case for case in prompt["test_cases"]
    )
    assert any("external stylesheets" in case for case in prompt["test_cases"])
    assert any(
        "A fresh website audit no longer reports WEBSITE-WEAK-CSP" in case
        for case in prompt["test_cases"]
    )
    assert any(
        "web/vercel.json:40 no longer contains the unsafe token" in case
        for case in prompt["test_cases"]
    )
    assert any(
        "Source verification confirms the responsible configuration at web/vercel.json:40" in step
        for step in prompt["validation_instructions"]
    )
    assert any("recorded source verification" in item for item in prompt["limitations"])
    assert any("No sandbox runner is configured" in item for item in prompt["limitations"])
    assert prompt["analysis_mode"] == "deterministic"
    assert prompt["ai_generated"] is False
    assert "not a verified source location" not in prompt["developer_prompt"]
    assert (
        "Verified CSP directive(s): style-src; script execution relaxed: no"
        in prompt["developer_prompt"]
    )
    assert "weakens script-injection protection" not in prompt["developer_prompt"]

    investigation = client.post(
        f"/api/v1/code/findings/{csp['id']}/investigate",
        json={"focus": "Confirm CSP directive impact from the verified source line"},
        headers=admin,
    )
    assert investigation.status_code == 200, investigation.text
    analysis = investigation.json()
    assert analysis["analysis_mode"] == "deterministic"
    assert analysis["provider"] == "deterministic"
    assert analysis["ai_generated"] is False
    assert analysis["where_exactly"] == "web/vercel.json:40"
    assert "style-src" in analysis["technical_root_cause"]
    assert "not in script-src or default-src" in analysis["technical_root_cause"]
    assert "rather than script injection" in analysis["technical_root_cause"]
    assert "web/vercel.json:40" in analysis["technical_root_cause"]
    assert "appears only in style-src" in analysis["security_impact"]
    assert "does not permit inline script execution" in analysis["security_impact"]
    supporting = " ".join(analysis["supporting_evidence"])
    assert "Source verification (human-confirmed): web/vercel.json:40" in supporting
    assert "affected directives: style-src; script execution relaxed: no" in supporting
    assert "Source verification (human-confirmed): web/vercel.json:40." in analysis[
        "confidence_analysis"
    ]
    assert "No language model was called" in analysis["confidence_analysis"]

    after = client.get(f"/api/v1/code/findings/{csp['id']}", headers=engineer).json()
    assert after["status"] == "triaged"
    assert after["severity"] == "low"

    report = client.get(
        "/api/v1/code/reports/audit",
        params={"repository_id": repository["id"]},
        headers=engineer,
    )
    assert report.status_code == 200, report.text
    report_body = report.json()
    report_finding = next(
        item for item in report_body["findings"] if item["rule_id"] == "WEBSITE-WEAK-CSP"
    )
    assert report_finding["location"] == "web/vercel.json:40"
    assert report_finding["severity"] == "low"
    assert report_finding["affected_layers"] == ["deployment", "frontend"]
    assert "style-src" in report_finding["root_cause"]
    assert report_finding["suggested_fix"]
    assert "googletagmanager" not in str(report_finding["evidence"])
    assert "style-src" in report_body["markdown"]
    assert "web/vercel.json:40" in report_body["markdown"]
    assert RECOMMENDED_LINE in report_body["markdown"]


def test_scan_trigger_modules_keep_blocked_and_queued_states_honest(client, demo_accounts):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(client, admin, full_name="acme/sample-backend")

    anonymous = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "sandbox", "modules": ["backend_security"]},
    )
    assert anonymous.status_code == 401

    no_scanners = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "sandbox", "modules": ["deployment_configuration"]},
        headers=engineer,
    )
    assert no_scanners.status_code == 422, no_scanners.text
    assert "do not run repository scanners" in no_scanners.json()["error"]["message"]

    unknown = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "sandbox", "modules": ["not_a_module"]},
        headers=engineer,
    )
    assert unknown.status_code == 422, unknown.text
    assert "Unknown audit modules" in unknown.json()["error"]["message"]

    triggered = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "sandbox", "modules": ["backend_security"]},
        headers=engineer,
    )
    assert triggered.status_code == 202, triggered.text
    job = triggered.json()["job"]
    assert job["status"] == "blocked"
    assert job["blocked_reason"] == "sandbox_not_configured"
    assert job["requested_scanners"]
    assert job["summary"]["audit_modules"] == ["backend_security"]
    assert triggered.json()["capabilities"]["sandbox_execution"] is False

    detail = client.get(f"/api/v1/code/scans/{job['id']}", headers=engineer).json()
    assert detail["status"] == "blocked"
    assert detail["executions"] == []
    assert detail["stage"].startswith("Blocked:")
    assert detail["blocked_checks"]
    assert all(check["status"] == "blocked" for check in detail["blocked_checks"])
    assert detail["checks_completed"] == 0

    website_repo = _create_repo(
        client,
        admin,
        full_name="acme/web-app",
        website_url=EXAMPLE_SITE,
        website_authorized=True,
    )
    queued = client.post(
        f"/api/v1/code/repositories/{website_repo['id']}/scans",
        json={
            "mode": "website_health",
            "modules": ["deployment_configuration", "frontend_security"],
        },
        headers=engineer,
    )
    assert queued.status_code == 202, queued.text
    queued_job = queued.json()["job"]
    assert queued_job["status"] == "queued"
    queued_detail = client.get(
        f"/api/v1/code/scans/{queued_job['id']}", headers=engineer
    ).json()
    assert queued_detail["status"] == "queued"
    assert "waiting for a scan worker" in queued_detail["stage"]
    assert queued_detail["stage"].startswith("Queued")


def test_audit_report_contains_findings_layers_validation_and_limitations(
    client, demo_accounts, db, monkeypatch
):
    monkeypatch.setattr(settings, "website_scan_allowed_hosts", [EXAMPLE_HOST])
    _install_website_probe(monkeypatch, WEAK_CSP_HEADERS)

    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(
        client,
        admin,
        website_url=EXAMPLE_SITE,
        website_authorized=True,
    )
    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "website_health", "modules": ["frontend_security", "deployment_configuration"]},
        headers=admin,
    )
    assert trigger.status_code == 202, trigger.text
    _drain_worker()

    response = client.get(
        "/api/v1/code/reports/audit",
        params={"repository_id": repository["id"]},
        headers=engineer,
    )
    assert response.status_code == 200, response.text
    report = response.json()

    assert report["scope_repository_id"] == repository["id"]
    assert report["scope_repository_full_name"] == repository["full_name"]
    assert report["generated_by"] == demo_accounts["engineer"]["email"]
    assert report["targets"] == [
        f"{repository['full_name']} (website: {repository['website_url']})"
    ]
    assert report["counts_by_layer"]["deployment"] == len(report["findings"])
    assert report["counts_by_layer"]["frontend"] >= 1
    assert report["counts_by_layer"]["database"] == 0
    assert sum(report["counts_by_status"].values()) == len(report["findings"])
    assert report["findings"]
    finding = next(
        item for item in report["findings"] if item["rule_id"] == "WEBSITE-WEAK-CSP"
    )
    assert finding["affected_layers"] == ["deployment", "frontend"]
    assert finding["primary_layer"] == "deployment"
    assert finding["file_path"] == ""
    assert finding["location"] == f"{EXAMPLE_SITE}/"
    assert finding["root_cause"]
    assert finding["developer_instructions"]
    assert finding["validation_status"] == "not_started"
    assert finding["evidence"]
    assert finding["false_positive_considerations"]

    modules = {module["key"]: module for module in report["modules"]}
    assert "deployment_configuration" in modules
    assert "payment_security" not in modules
    assert "ai_calling_security" not in modules
    assert report["unsupported_checks"]
    assert any("requires_configuration" in item for item in report["unsupported_checks"])
    assert any("unsupported" in item for item in report["unsupported_checks"])
    assert report["validation"]["sandbox_available"] is False
    assert "No isolated sandbox runner is configured" in report["validation"]["static_only_note"]
    assert report["validation"]["patches_total"] == 0
    assert report["recommendations"]
    assert any(
        "Deployment: review HTTPS/TLS" in item for item in report["recommendations"]
    )
    assert any(
        "Frontend: resolve browser-security findings" in item for item in report["recommendations"]
    )
    residual = " ".join(report["residual_risks"])
    assert "No isolated sandbox runner is configured" in residual
    assert "AgentOPS never modifies the target repository" in residual

    markdown = report["markdown"]
    assert markdown.startswith("# AgentOPS Audit Report")
    for heading in (
        "## Executive summary",
        "## Findings by severity",
        "## Findings by application layer",
        "## Audit scope modules and check support",
        "## Unsupported or blocked checks",
        "## Findings",
        "## Validation status",
        "## Recommendations",
        "## Residual risks",
    ):
        assert heading in markdown
    assert finding["rule_id"] in markdown
    assert "Affected layer(s): Deployment, Frontend" in markdown
    assert "Sandbox available: no" in markdown

    # The org-wide report covers every repository in the caller's organization.
    all_org = client.get("/api/v1/code/reports/audit", headers=engineer).json()
    assert all_org["scope_repository_id"] is None
    assert all_org["targets"] == report["targets"]
    assert all_org["executive_summary"].startswith("Audit report for all repositories")
    assert len(all_org["findings"]) == len(report["findings"])

    other_org = _other_org_headers(db)
    # Another organization sees an empty report, never this tenant's findings.
    other_report = client.get("/api/v1/code/reports/audit", headers=other_org).json()
    assert other_report["scope_repository_id"] is None
    assert other_report["targets"] == []
    assert other_report["findings"] == []
    assert "No findings recorded for this scope." in other_report["markdown"]

    isolated = client.get(
        "/api/v1/code/reports/audit",
        params={"repository_id": repository["id"]},
        headers=other_org,
    )
    assert isolated.status_code == 404
