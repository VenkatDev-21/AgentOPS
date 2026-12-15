"""Code Intelligence domain tests.

These exercise real code paths: RBAC, tenant isolation, queue claiming, fixture
ingestion, finding lifecycle, patch validation, approval rules, blocked pull
requests and webhook signature verification. Nothing here calls a real scanner,
GitHub or an LLM; the absence of those capabilities is asserted instead.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid

from sqlalchemy import select

from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.models.code import WebhookEvent
from app.db.models.enums import RoleName
from app.db.models.identity import Organization, Role, User
from app.db.session import SessionLocal
from app.repositories.code_intelligence import PatchRepository
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login

DEMO_DIFF = """diff --git a/app/payments/charge.py b/app/payments/charge.py
--- a/app/payments/charge.py
+++ b/app/payments/charge.py
@@ -1,4 +1,4 @@
 import os
-import typing
+from typing import Any
 x = 1
"""


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _create_demo_repository(client, headers, **overrides) -> dict:
    payload = {
        "full_name": "acme/payments-api",
        "description": "Synthetic repository used by the demo",
        "default_branch": "main",
        "language": "python",
        "is_demo": True,
        **overrides,
    }
    response = client.post("/api/v1/code/repositories", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _queue_demo_scan(client, headers, repository_id: str) -> dict:
    response = client.post(
        f"/api/v1/code/repositories/{repository_id}/scans",
        json={"mode": "demo_fixture"},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    return response.json()


def _drain_worker() -> None:
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass


def _scanned_finding(client, demo_accounts, role: str = "engineer") -> tuple[dict, dict]:
    """Register a demo repository (admin), scan it and return repository + finding."""
    admin = _headers(client, demo_accounts, "admin")
    headers = admin if role == "admin" else _headers(client, demo_accounts, role)
    repository = _create_demo_repository(client, admin)
    _queue_demo_scan(client, admin, repository["id"])
    _drain_worker()

    response = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"], "page_size": 50},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert items, "demo scan produced no findings"
    finding = client.get(f"/api/v1/code/findings/{items[0]['id']}", headers=headers).json()
    return repository, finding


def test_demo_scan_produces_labelled_findings(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    repository = _create_demo_repository(client, headers)
    trigger = _queue_demo_scan(client, headers, repository["id"])

    assert trigger["deduplicated"] is False
    assert trigger["job"]["status"] == "queued"
    assert trigger["capabilities"]["sandbox_execution"] is False

    _drain_worker()

    scan = client.get(f"/api/v1/code/scans/{trigger['job']['id']}", headers=headers).json()
    assert scan["status"] == "succeeded"
    assert scan["is_demo"] is True
    assert scan["findings_created"] > 0
    assert scan["executions"], "no per-scanner execution rows recorded"
    assert all(row["status"] in {"succeeded", "skipped"} for row in scan["executions"])

    findings = client.get(
        "/api/v1/code/findings", params={"repository_id": repository["id"]}, headers=headers
    ).json()
    assert findings["total"] == scan["findings_created"]
    assert all(item["is_demo"] for item in findings["items"])
    assert all(item["kind"] == "scanner" for item in findings["items"])

    detail = client.get(
        f"/api/v1/code/repositories/{repository['id']}", headers=headers
    ).json()
    assert detail["last_scan_status"] == "succeeded"
    assert detail["open_findings"] == findings["total"]


def test_duplicate_scan_trigger_is_deduplicated(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    repository = _create_demo_repository(client, headers)

    first = _queue_demo_scan(client, headers, repository["id"])
    second = _queue_demo_scan(client, headers, repository["id"])

    assert second["deduplicated"] is True
    assert second["job"]["id"] == first["job"]["id"]


def test_sandbox_scan_without_runner_is_blocked(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    repository = _create_demo_repository(client, headers, is_demo=False)

    response = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "sandbox"},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    job = response.json()["job"]
    assert job["status"] == "blocked"
    assert job["blocked_reason"] == "sandbox_not_configured"


def test_viewer_is_read_only(client, demo_accounts):
    admin = _headers(client, demo_accounts, "admin")
    repository = _create_demo_repository(client, admin)
    viewer = _headers(client, demo_accounts, "viewer")

    listing = client.get("/api/v1/code/findings", headers=viewer)
    assert listing.status_code == 200

    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "demo_fixture"},
        headers=viewer,
    )
    assert trigger.status_code == 403

    create = client.post(
        "/api/v1/code/repositories",
        json={"full_name": "acme/other", "language": "python"},
        headers=viewer,
    )
    assert create.status_code == 403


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


def test_cross_organization_access_is_not_found(client, demo_accounts, db):
    headers = _headers(client, demo_accounts)
    repository = _create_demo_repository(client, headers)
    stranger = _other_org_headers(db)

    assert client.get(
        f"/api/v1/code/repositories/{repository['id']}", headers=stranger
    ).status_code == 404
    assert client.get(
        f"/api/v1/code/repositories/{repository['id']}/scans", headers=stranger
    ).status_code == 404
    assert client.get("/api/v1/code/findings", headers=stranger).json()["total"] == 0
    assert client.get("/api/v1/code/summary", headers=stranger).json()["repositories"] == 0


def test_patch_requires_second_reviewer_and_records_blocked_pr(client, demo_accounts, db):
    engineer = _headers(client, demo_accounts, "engineer")
    admin = _headers(client, demo_accounts, "admin")
    _, finding = _scanned_finding(client, demo_accounts)

    created = client.post(
        f"/api/v1/code/findings/{finding['id']}/patches",
        json={
            "title": "Remove unused import",
            "summary": "Drops an unused import flagged by Ruff.",
            "diff": DEMO_DIFF,
            "risk_level": "low",
        },
        headers=engineer,
    )
    assert created.status_code == 201, created.text
    patch = created.json()
    assert patch["status"] == "awaiting_approval"
    assert patch["validation_status"] == "partial"
    assert patch["files"][0]["path"] == "app/payments/charge.py"
    assert any(
        check["name"] == "repository_tests" and check["status"] == "not_run"
        for check in patch["validations"][0]["checks"]
    )

    self_review = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=engineer,
    )
    assert self_review.status_code == 403, self_review.text

    no_ack = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved"},
        headers=admin,
    )
    assert no_ack.status_code == 422, no_ack.text

    approved = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["approvals"][0]["acknowledged_tests_not_run"] is True

    pull_request = client.post(
        f"/api/v1/code/patches/{patch['id']}/pull-request",
        json={"head_branch_ready": True},
        headers=admin,
    )
    assert pull_request.status_code == 201, pull_request.text
    record = pull_request.json()
    assert record["status"] == "blocked"
    assert record["blocked_reason"] in {"github_not_configured", "fix_branch_not_pushed"}
    assert record["url"] is None
    assert record["number"] is None

    reopened = client.get(f"/api/v1/code/findings/{finding['id']}", headers=admin).json()
    assert reopened["status"] == "in_progress"
    assert reopened["patches"][0]["id"] == patch["id"]

    # The stored diff is the one that was reviewed, not a regenerated guess.
    stored = PatchRepository(db).get(uuid.UUID(patch["id"]))
    assert stored is not None
    assert stored.diff == DEMO_DIFF


def test_default_branch_patch_is_rejected(client, demo_accounts):
    engineer = _headers(client, demo_accounts, "engineer")
    _, finding = _scanned_finding(client, demo_accounts)

    response = client.post(
        f"/api/v1/code/findings/{finding['id']}/patches",
        json={"title": "Bad branch", "diff": DEMO_DIFF, "branch_name": "main"},
        headers=engineer,
    )
    assert response.status_code == 422, response.text


def test_finding_lifecycle_and_comments(client, demo_accounts):
    engineer = _headers(client, demo_accounts, "engineer")
    _, finding = _scanned_finding(client, demo_accounts)
    base = f"/api/v1/code/findings/{finding['id']}"

    comment = client.post(f"{base}/comments", json={"body": "Triage: real issue."}, headers=engineer)
    assert comment.status_code == 201, comment.text

    triaged = client.patch(f"{base}", json={"status": "triaged"}, headers=engineer)
    assert triaged.json()["status"] == "triaged"

    fixed = client.patch(f"{base}", json={"status": "fixed"}, headers=engineer)
    assert fixed.json()["status"] == "fixed"
    assert fixed.json()["comments"][0]["body"] == "Triage: real issue."

    # A fixed finding may only be reopened; other transitions are refused.
    blocked = client.patch(f"{base}", json={"status": "in_progress"}, headers=engineer)
    assert blocked.status_code == 409, blocked.text

    reopened = client.patch(f"{base}", json={"status": "open"}, headers=engineer)
    assert reopened.json()["status"] == "open"


def test_investigation_is_deterministic_without_a_live_model(client, demo_accounts):
    engineer = _headers(client, demo_accounts, "engineer")
    _, finding = _scanned_finding(client, demo_accounts)

    response = client.post(
        f"/api/v1/code/findings/{finding['id']}/investigate",
        json={"focus": "why did lint fail"},
        headers=engineer,
    )
    assert response.status_code == 200, response.text
    investigation = response.json()
    assert investigation["ai_generated"] is False
    assert investigation["provider"] == "deterministic"
    assert investigation["evidence"]
    assert "no language model" in investigation["reasoning"].lower()


def test_investigation_listing_is_scoped(client, demo_accounts, db):
    headers = _headers(client, demo_accounts, "engineer")
    repository, finding = _scanned_finding(client, demo_accounts, "engineer")

    run = client.post(
        f"/api/v1/code/findings/{finding['id']}/investigate", json={}, headers=headers
    )
    assert run.status_code == 200, run.text

    listing = client.get("/api/v1/code/investigations", headers=headers)
    assert listing.status_code == 200, listing.text
    items = listing.json()["items"]
    assert any(item["finding_title"] == finding["title"] for item in items)
    assert all(item["repository_full_name"] for item in items)
    assert any(item["provider"] == "deterministic" and not item["ai_generated"] for item in items)

    by_repo = client.get(
        f"/api/v1/code/investigations?repository_id={repository['id']}", headers=headers
    ).json()
    assert by_repo["total"] == listing.json()["total"]

    other = _other_org_headers(db)
    assert client.get("/api/v1/code/investigations", headers=other).json()["total"] == 0


def test_webhook_rejects_bad_signature_and_dedupes_delivery(client, db):
    allowed = dict(settings.model_dump())
    settings.github_webhook_secret = "whsec_test_only"
    try:
        body = json.dumps({"action": "created", "installation": {"id": 4242}}).encode()
        bad = client.post(
            "/api/v1/code/github/webhook",
            content=body,
            headers={
                "X-GitHub-Event": "installation",
                "X-GitHub-Delivery": "delivery-1",
                "X-Hub-Signature-256": "sha256=deadbeef",
                "Content-Type": "application/json",
            },
        )
        assert bad.status_code == 401

        signature = "sha256=" + hmac.new(
            b"whsec_test_only", body, hashlib.sha256
        ).hexdigest()
        headers = {
            "X-GitHub-Event": "installation",
            "X-GitHub-Delivery": "delivery-1",
            "X-Hub-Signature-256": signature,
            "Content-Type": "application/json",
        }
        first = client.post("/api/v1/code/github/webhook", content=body, headers=headers)
        assert first.status_code == 200, first.text
        second = client.post("/api/v1/code/github/webhook", content=body, headers=headers)
        assert second.status_code == 200
        assert second.json()["status"] == "duplicate"
    finally:
        settings.github_webhook_secret = allowed["github_webhook_secret"]


def test_webhook_verifies_signature_before_parsing_and_acknowledges_ping(client, db):
    allowed = dict(settings.model_dump())
    settings.github_webhook_secret = "whsec_test_only"
    try:
        malformed = client.post(
            "/api/v1/code/github/webhook",
            content=b"{not-json",
            headers={
                "X-GitHub-Event": "ping",
                "X-GitHub-Delivery": "bad-json-delivery",
                "X-Hub-Signature-256": "sha256=deadbeef",
                "Content-Type": "application/json",
            },
        )
        assert malformed.status_code == 401, malformed.text

        body = json.dumps(
            {
                "zen": "Speak like a human.",
                "hook_id": 725305180,
                "hook": {"type": "App", "active": True},
            }
        ).encode()
        signature = "sha256=" + hmac.new(
            b"whsec_test_only", body, hashlib.sha256
        ).hexdigest()
        response = client.post(
            "/api/v1/code/github/webhook",
            content=body,
            headers={
                "X-GitHub-Event": "ping",
                "X-GitHub-Delivery": "ping-delivery-1",
                "X-Hub-Signature-256": signature,
                "Content-Type": "application/json",
            },
        )
        assert response.status_code == 200, response.text
        assert response.json() == {
            "status": "processed",
            "event": "ping",
            "delivery_id": "ping-delivery-1",
        }
        db.expire_all()
        row = db.execute(
            select(WebhookEvent).where(WebhookEvent.delivery_id == "ping-delivery-1")
        ).scalars().one()
        assert row.event == "ping"
        assert str(row.status) == "processed"
        assert row.error is None
    finally:
        settings.github_webhook_secret = allowed["github_webhook_secret"]


def test_github_status_reports_missing_credentials(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    status = client.get("/api/v1/code/github/status", headers=headers)
    assert status.status_code == 200, status.text
    payload = status.json()
    assert payload["configured"] is False
    assert "GITHUB_APP_ID" in payload["missing_settings"]
    assert payload["installations"] == 0

    blocked = client.post(
        "/api/v1/code/github/installations", json={"installation_id": 123}, headers=headers
    )
    assert blocked.status_code == 503
    assert blocked.json()["error"]["details"]["missing"]


def test_capabilities_and_settings_are_honest(client, demo_accounts):
    viewer = _headers(client, demo_accounts, "viewer")
    capabilities = client.get("/api/v1/code/capabilities", headers=viewer).json()
    assert capabilities["sandbox_execution"] is False
    assert capabilities["github_configured"] is False
    assert capabilities["demo_scans"] is True

    assert client.get("/api/v1/code/settings", headers=viewer).status_code == 403
    settings_payload = client.get(
        "/api/v1/code/settings", headers=_headers(client, demo_accounts, "admin")
    ).json()
    assert {spec["key"] for spec in settings_payload["scanners"]} >= {
        "ruff",
        "bandit",
        "eslint",
        "spotbugs",
    }
    assert settings_payload["sandbox"]["available"] is False
