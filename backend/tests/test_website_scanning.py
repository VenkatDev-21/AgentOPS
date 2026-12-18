"""Authorized website discovery and health audit tests.

All HTTP traffic is served by an ``httpx.MockTransport`` and the TLS handshake
is replaced by a deterministic stub, so no real network request is made. The
tests assert evidence-backed findings, strict same-host scope, SSRF fail-closed
behaviour, and that browser console errors are reported as unsupported.
"""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.core.config import settings
from app.core.errors import UnprocessableError
from app.db.models.code import Repository
from app.db.session import SessionLocal
from app.services import website_audit
from app.services.scan_queue import enqueue_scan
from app.services.website_audit import TLSProbe, normalize_website_url
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _register(
    client,
    headers,
    *,
    full_name: str = "acme/storefront",
    website_url: str | None = "https://example.com",
    website_authorized: bool = True,
    **overrides,
) -> dict:
    payload = {
        "full_name": full_name,
        "description": "Website under test",
        "default_branch": "main",
        "language": "typescript",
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


def _trigger_website_scan(client, headers, repository_id: str) -> dict:
    response = client.post(
        f"/api/v1/code/repositories/{repository_id}/scans",
        json={"mode": "website_health"},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    return response.json()


def _drain_worker() -> None:
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass


def _ok_tls() -> TLSProbe:
    return TLSProbe(
        ok=True,
        protocol="TLSv1.2",
        cipher="ECDHE-RSA-AES256-GCM-SHA384",
        not_after="Mar 15 12:00:00 2027 GMT",
        days_remaining=90,
    )


def test_normalize_website_url_rejects_unsafe_targets():
    assert normalize_website_url("  https://Example.com/#frag ") == "https://example.com/"
    assert normalize_website_url("http://example.com/app?x=1", []) == "http://example.com/app?x=1"
    assert normalize_website_url("http://10.0.0.5/", ["10.0.0.5"]) == "http://10.0.0.5/"

    for bad in (
        "",
        "ftp://example.com",
        "https://user:pass@example.com",
        "https://",
        "http://127.0.0.1:8000",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/",
    ):
        with pytest.raises(UnprocessableError):
            normalize_website_url(bad)


def test_website_registration_requires_explicit_authorization(client, demo_accounts):
    admin = _headers(client, demo_accounts, "admin")

    unauthorized = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/no-auth",
            "website_url": "https://example.com",
            "website_authorized": False,
        },
        headers=admin,
    )
    assert unauthorized.status_code == 422
    assert "authorized" in unauthorized.json()["error"]["message"]

    private_literal = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/private-target",
            "website_url": "http://127.0.0.1:9000",
            "website_authorized": True,
        },
        headers=admin,
    )
    assert private_literal.status_code == 422

    auth_without_url = client.post(
        "/api/v1/code/repositories",
        json={"full_name": "acme/url-missing", "website_authorized": True},
        headers=admin,
    )
    assert auth_without_url.status_code == 422

    # Anonymous callers cannot register repositories at all.
    anonymous_attempt = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/anonymous-site",
            "website_url": "https://example.com",
            "website_authorized": True,
        },
    )
    assert anonymous_attempt.status_code == 401

    repository = _register(client, admin)
    assert repository["website_url"] == "https://example.com/"
    assert repository["website_authorized"] is True
    assert repository["website_scan_status"] is None


def test_website_scan_records_evidence_backed_findings(client, demo_accounts, monkeypatch):
    monkeypatch.setattr(settings, "website_scan_allowed_hosts", ["example.com"])
    requests: list[str] = []

    page = (
        "<!doctype html><html><head>"
        '<link rel="stylesheet" href="/assets/app.css">'
        '<script src="/assets/app.js"></script>'
        "</head><body>"
        '<a href="/about">About</a>'
        '<a href="/missing">Missing</a>'
        '<a href="https://external.test/page">External</a>'
        '<a href="/api/status">API</a>'
        '<form action="http://insecure.test/submit" method="post"></form>'
        "</body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requests.append(url)
        assert "external.test" not in url, "off-scope link must never be requested"
        assert "insecure.test" not in url, "form actions must never be submitted"
        if url == "https://example.com/":
            return httpx.Response(
                200,
                headers={
                    "content-type": "text/html; charset=utf-8",
                    "server": "nginx/1.25.3",
                    "x-powered-by": "Express",
                    "set-cookie": "session=abc123secret; Path=/; HttpOnly",
                },
                text=page,
                request=request,
            )
        if url == "https://example.com/about":
            return httpx.Response(200, headers={"content-type": "text/html"}, text="ok", request=request)
        if url == "https://example.com/missing":
            return httpx.Response(
                404, headers={"content-type": "text/html"}, text="not found", request=request
            )
        if url == "https://example.com/api/status":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text="<html>fallback</html>",
                request=request,
            )
        if url == "https://example.com/assets/app.css":
            return httpx.Response(
                200,
                headers={"content-type": "text/css", "cache-control": "public, max-age=31536000"},
                text="body{}",
                request=request,
            )
        if url == "https://example.com/assets/app.js":
            return httpx.Response(
                200,
                headers={"content-type": "application/javascript", "content-length": "900000"},
                content=b"console.log(1);",
                request=request,
            )
        raise AssertionError(f"Unexpected request: {url}")

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        website_audit,
        "_client_factory",
        lambda **kwargs: httpx.Client(transport=transport, **kwargs),
    )
    monkeypatch.setattr(website_audit, "probe_tls", lambda host, port, timeout: _ok_tls())

    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _register(client, admin)

    trigger = _trigger_website_scan(client, engineer, repository["id"])
    assert trigger["job"]["status"] == "queued"
    assert trigger["job"]["requested_scanners"] == ["website_health"]

    _drain_worker()

    scan = client.get(f"/api/v1/code/scans/{trigger['job']['id']}", headers=engineer).json()
    assert scan["status"] == "succeeded", scan
    assert scan["is_demo"] is False
    assert scan["execution_mode"] == "website_health"
    assert scan["findings_created"] >= 10
    execution_scanners = {row["scanner"] for row in scan["executions"]}
    assert {
        "website_availability",
        "website_security_headers",
        "website_tls",
        "website_discovery",
        "website_frontend",
        "website_performance",
        "website_deployment",
    } <= execution_scanners
    assert all(row["status"] == "succeeded" for row in scan["executions"])

    details = scan["summary"]["details"]
    assert details["browser_console_errors"]["supported"] is False
    assert "no browser runner" in details["browser_console_errors"]["reason"].lower()
    assert details["requests_made"] <= details["request_limit"]
    assert "Browser console errors were not collected" in scan["summary"]["notice"]

    findings = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"], "page_size": 100},
        headers=engineer,
    ).json()
    items = findings["items"]
    rule_ids = {item["rule_id"] for item in items}
    expected = {
        "WEBSITE-MISSING-CSP",
        "WEBSITE-MISSING-HSTS",
        "WEBSITE-MISSING-NOSNIFF",
        "WEBSITE-MISSING-FRAME-OPTIONS",
        "WEBSITE-MISSING-REFERRER-POLICY",
        "WEBSITE-COOKIE-FLAGS",
        "WEBSITE-SERVER-VERSION",
        "WEBSITE-POWERED-BY",
        "WEBSITE-BROKEN-LINK",
        "WEBSITE-API-HTML-RESPONSE",
        "WEBSITE-ASSET-LARGE",
        "WEBSITE-ASSET-NO-CACHE",
        "WEBSITE-MIXED-CONTENT",
    }
    missing = expected - rule_ids
    assert not missing, f"missing expected findings: {sorted(missing)}"
    assert all(item["scanner"] == "website_health" for item in items)
    assert all(item["is_demo"] is False for item in items)

    # Evidence is present and secret cookie/token values are never stored.
    cookie_finding = next(item for item in items if item["rule_id"] == "WEBSITE-COOKIE-FLAGS")
    detail = client.get(f"/api/v1/code/findings/{cookie_finding['id']}", headers=engineer).json()
    assert detail["evidence"]["cookie_name"] == "session"
    assert "Secure" in detail["evidence"]["missing_flags"]
    assert "abc123secret" not in str(detail["evidence"])
    assert "abc123secret" not in detail["snippet"]

    with SessionLocal() as session:
        rows = session.query(Repository).filter(Repository.id == uuid.UUID(repository["id"])).all()
        assert rows and rows[0].last_website_scan_at is not None

    repository_detail = client.get(
        f"/api/v1/code/repositories/{repository['id']}", headers=engineer
    ).json()
    assert repository_detail["website_scan_status"] == "succeeded"
    assert repository_detail["last_website_scan_at"] is not None
    assert len(requests) <= settings.website_scan_max_requests


def test_offsite_redirect_is_reported_and_not_followed(client, demo_accounts, monkeypatch):
    monkeypatch.setattr(settings, "website_scan_allowed_hosts", ["example.com"])
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested.append(url)
        assert url == "https://example.com/", f"off-scope redirect followed: {url}"
        return httpx.Response(
            302,
            headers={"location": "https://elsewhere.test/landing"},
            request=request,
        )

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        website_audit,
        "_client_factory",
        lambda **kwargs: httpx.Client(transport=transport, **kwargs),
    )
    monkeypatch.setattr(website_audit, "probe_tls", lambda host, port, timeout: _ok_tls())

    admin = _headers(client, demo_accounts, "admin")
    repository = _register(client, admin)
    trigger = _trigger_website_scan(client, admin, repository["id"])
    _drain_worker()

    assert requested == ["https://example.com/"]
    scan = client.get(f"/api/v1/code/scans/{trigger['job']['id']}", headers=admin).json()
    assert scan["status"] == "succeeded"
    assert scan["summary"]["details"]["redirects"][0]["event"] == "offsite"

    findings = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"]},
        headers=admin,
    ).json()["items"]
    offsite = [item for item in findings if item["rule_id"] == "WEBSITE-REDIRECT-OFFSITE"]
    assert offsite, "off-site redirect was not reported"
    assert offsite[0]["category"] == "links"


def test_website_scan_rejects_private_resolution_and_unapproved_targets(
    client, demo_accounts, monkeypatch
):
    admin = _headers(client, demo_accounts, "admin")

    # 1. Registered URL without authorization cannot be triggered via the API.
    repository = _register(
        client,
        admin,
        full_name="acme/pending-auth",
        website_url=None,
        website_authorized=False,
    )
    update = client.patch(
        f"/api/v1/code/repositories/{repository['id']}",
        json={"website_url": "https://example.com"},
        headers=admin,
    )
    assert update.status_code == 200, update.text
    assert update.json()["website_authorized"] is False

    refused = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "website_health"},
        headers=admin,
    )
    assert refused.status_code == 422
    assert "authorized" in refused.json()["error"]["message"]

    with SessionLocal() as session:
        repo = session.get(Repository, uuid.UUID(repository["id"]))
        assert repo is not None
        job, _ = enqueue_scan(session, repo, mode="website_health", requested_by_id=None)
        session.commit()
        job_id = job.id
    _drain_worker()
    blocked = client.get(f"/api/v1/code/scans/{job_id}", headers=admin).json()
    assert blocked["status"] == "blocked"
    assert blocked["blocked_reason"] == "website_not_authorized"

    # 2. Changing the target clears prior authorization.
    authorized = _register(client, admin, full_name="acme/reauthorize")
    patched = client.patch(
        f"/api/v1/code/repositories/{authorized['id']}",
        json={"website_url": "https://other.example.org"},
        headers=admin,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["website_url"] == "https://other.example.org/"
    assert patched.json()["website_authorized"] is False

    # 3. A host resolving to a private address fails closed at scan time.
    monkeypatch.setattr(settings, "website_scan_allowed_hosts", [])
    monkeypatch.setattr(
        "app.core.ssrf.socket.getaddrinfo",
        lambda host, port: [(2, 1, 6, "", ("127.0.0.1", 0))],
    )
    target = _register(client, admin, full_name="acme/internal-facing")
    trigger = _trigger_website_scan(client, admin, target["id"])
    _drain_worker()
    rejected = client.get(f"/api/v1/code/scans/{trigger['job']['id']}", headers=admin).json()
    assert rejected["status"] == "blocked"
    assert rejected["blocked_reason"] == "website_target_rejected"


def test_website_scan_module_without_url_is_blocked(client, demo_accounts, db):
    admin = _headers(client, demo_accounts, "admin")
    repository = _register(
        client,
        admin,
        full_name="acme/no-website",
        website_url=None,
        website_authorized=False,
    )
    with SessionLocal() as session:
        repo = session.get(Repository, uuid.UUID(repository["id"]))
        assert repo is not None
        job, _ = enqueue_scan(session, repo, mode="website_health")
        session.commit()
        job_id = job.id
    _drain_worker()
    blocked = client.get(f"/api/v1/code/scans/{job_id}", headers=admin).json()
    assert blocked["status"] == "blocked"
    assert blocked["blocked_reason"] == "website_not_configured"


def test_tls_verification_failure_is_reported_as_a_finding(client, demo_accounts, monkeypatch):
    monkeypatch.setattr(settings, "website_scan_allowed_hosts", ["example.com"])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<html><body>ok</body></html>",
            request=request,
        )

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        website_audit,
        "_client_factory",
        lambda **kwargs: httpx.Client(transport=transport, **kwargs),
    )
    monkeypatch.setattr(
        website_audit,
        "probe_tls",
        lambda host, port, timeout: TLSProbe(verify_error="certificate verify failed: self-signed"),
    )

    admin = _headers(client, demo_accounts, "admin")
    repository = _register(client, admin)
    trigger = _trigger_website_scan(client, admin, repository["id"])
    _drain_worker()

    findings = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"]},
        headers=admin,
    ).json()["items"]
    tls = next(item for item in findings if item["rule_id"] == "WEBSITE-TLS-INVALID")
    assert tls["severity"] == "high"
    detail = client.get(f"/api/v1/code/findings/{tls['id']}", headers=admin).json()
    assert "self-signed" in detail["evidence"]["verify_error"]
    assert trigger["job"]["id"]
