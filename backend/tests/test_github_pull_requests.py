"""Pull request retry and branch-verification tests (offline only).

No test reaches GitHub: ``GithubAppClient`` is replaced with the in-memory
``FakeGithubClient``. The workflow asserted here is:

    approved patch -> blocked record -> branch verified on GitHub -> PR open

A blocked or failed record is reused in place on retry; approval decisions and
reviewer rows are never modified by a retry.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

import app.services.github_service as github_service_module
from app.db.models.audit import AuditEvent
from app.db.models.code import (
    PatchApproval,
    PullRequestRecord,
    Repository,
)
from app.db.models.enums import PullRequestStatus
from app.db.session import SessionLocal
from app.services.github_service import GithubApiError, GithubAppClient
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login
from tests.github_test_utils import (
    FakeGithubClient,
    admin_user,
    configure_github,
    github_private_key_pem,
    seed_installation,
)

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


def _drain_worker() -> None:
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass


def _approved_patch(client, db, demo_accounts, monkeypatch, *, configured: bool = True):
    """Create a scanned finding, an approved patch and a GitHub-linked repo."""
    configure_github(monkeypatch, configured=configured)
    fake = FakeGithubClient()
    monkeypatch.setattr(
        github_service_module, "GithubAppClient", lambda: fake, raising=True
    )
    admin_row = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin_row.organization_id)
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")

    created = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/payments-api",
            "description": "Pull request workflow test repository",
            "default_branch": "main",
            "language": "python",
            "is_demo": True,
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    repository = created.json()

    with SessionLocal() as session:
        row = session.get(Repository, uuid.UUID(repository["id"]))
        assert row is not None
        row.installation_id = installation.id
        row.github_repo_id = 1001
        row.clone_url = "https://github.com/acme/payments-api.git"
        session.commit()

    scan = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "demo_fixture"},
        headers=admin,
    )
    assert scan.status_code == 202, scan.text
    _drain_worker()

    findings = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"], "page_size": 50},
        headers=engineer,
    )
    assert findings.status_code == 200, findings.text
    finding = findings.json()["items"][0]

    patch_response = client.post(
        f"/api/v1/code/findings/{finding['id']}/patches",
        json={
            "title": "Remove unused import",
            "summary": "Drops an unused import flagged by Ruff.",
            "diff": DEMO_DIFF,
            "risk_level": "low",
        },
        headers=engineer,
    )
    assert patch_response.status_code == 201, patch_response.text
    patch = patch_response.json()
    assert patch["status"] == "awaiting_approval"
    assert patch["validation_status"] == "partial"

    approved = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text
    patch = approved.json()
    assert patch["status"] == "approved"
    return {
        "admin": admin,
        "engineer": engineer,
        "installation": installation,
        "repository": repository,
        "finding": finding,
        "patch": patch,
        "fake": fake,
        "admin_id": admin_row.id,
        "organization_id": admin_row.organization_id,
    }


def _request_pr(
    client, headers, patch_id: str, *, head_branch_ready: bool = True, **extra
):
    return client.post(
        f"/api/v1/code/patches/{patch_id}/pull-request",
        json={"head_branch_ready": head_branch_ready, **extra},
        headers=headers,
    )


def _snapshot(patch_id: str):
    """Read persisted PR rows and approvals in a fresh session."""
    with SessionLocal() as session:
        prs = list(
            session.execute(
                select(PullRequestRecord).where(
                    PullRequestRecord.patch_id == uuid.UUID(patch_id)
                )
            )
            .scalars()
            .all()
        )
        approvals = list(
            session.execute(
                select(PatchApproval).where(
                    PatchApproval.patch_id == uuid.UUID(patch_id)
                )
            )
            .scalars()
            .all()
        )
        return prs, approvals


def _approval_view(approval: PatchApproval) -> tuple:
    return (
        approval.id,
        str(approval.status),
        approval.acknowledged_tests_not_run,
        approval.decided_by_id,
        approval.comment,
    )


def _audit_count(org_id, action: str) -> int:
    from app.db.models.code import RepositoryAuditEvent

    with SessionLocal() as session:
        return int(
            session.execute(
                select(func.count(RepositoryAuditEvent.id)).where(
                    RepositoryAuditEvent.organization_id == org_id,
                    RepositoryAuditEvent.action == action,
                )
            ).scalar_one()
        )


def _audit_log_count(org_id, action: str) -> int:
    with SessionLocal() as session:
        return int(
            session.execute(
                select(func.count(AuditEvent.id)).where(
                    AuditEvent.organization_id == org_id,
                    AuditEvent.action == action,
                )
            ).scalar_one()
        )


def test_blocked_to_branch_ready_opens_pr_in_place_and_preserves_approval(
    client, db, demo_accounts, monkeypatch
):
    ctx = _approved_patch(client, db, demo_accounts, monkeypatch)
    patch = ctx["patch"]
    fake: FakeGithubClient = ctx["fake"]
    admin = ctx["admin"]
    branch = patch["branch_name"]
    assert branch.startswith("agentops/fix-")

    _, approvals_before = _snapshot(patch["id"])
    assert len(approvals_before) == 1
    approval_before = _approval_view(approvals_before[0])
    assert approval_before[1] == "approved"
    assert approval_before[2] is True

    # 1. The preflight flag is false: blocked before any GitHub call.
    first = _request_pr(client, admin, patch["id"], head_branch_ready=False)
    assert first.status_code == 201, first.text
    record = first.json()
    assert record["status"] == "blocked"
    assert record["blocked_reason"] == "fix_branch_not_pushed"
    assert record["number"] is None and record["url"] is None
    assert record["head_branch"] == branch
    assert record["base_branch"] == "main"
    record_id = record["id"]
    assert fake.branch_calls == []
    assert fake.pr_calls == []

    # 2. The client asserts ready, but GitHub says the branch does not exist.
    fake.branch_exists_result = False
    second = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert second.status_code == 201, second.text
    blocked = second.json()
    assert blocked["id"] == record_id
    assert blocked["status"] == "blocked"
    assert blocked["blocked_reason"] == "fix_branch_not_pushed"
    assert "not found on GitHub" in blocked["error"]
    assert len(fake.branch_calls) == 1
    assert fake.branch_calls[0] == {
        "installation_id": ctx["installation"].installation_id,
        "owner": "acme",
        "repo": "payments-api",
        "branch": branch,
    }
    assert fake.pr_calls == []

    # 3. The branch now exists: the same record is opened as a real PR.
    fake.branch_exists_result = True
    opened = _request_pr(
        client,
        admin,
        patch["id"],
        head_branch_ready=True,
        title="Fix the import wording",
    )
    assert opened.status_code == 201, opened.text
    pr = opened.json()
    assert pr["id"] == record_id
    assert pr["status"] == "open"
    assert pr["number"] == 42
    assert pr["url"] == "https://github.com/acme/payments-api/pull/42"
    assert pr["blocked_reason"] is None
    assert pr["error"] is None
    assert len(fake.branch_calls) == 2
    assert len(fake.pr_calls) == 1
    pr_call = fake.pr_calls[0]
    assert pr_call["installation_id"] == ctx["installation"].installation_id
    assert pr_call["owner"] == "acme"
    assert pr_call["repo"] == "payments-api"
    assert pr_call["head"] == branch
    assert pr_call["base"] == "main"
    assert pr_call["title"] == "Fix the import wording"
    assert pr_call["body"]

    prs, approvals_after = _snapshot(patch["id"])
    assert len(prs) == 1
    assert prs[0].id == uuid.UUID(record_id)
    assert str(prs[0].status) == PullRequestStatus.OPEN
    assert len(approvals_after) == 1
    assert _approval_view(approvals_after[0]) == approval_before

    # The patch stays approved and cannot be approved a second time.
    detail = client.get(
        f"/api/v1/code/patches/{patch['id']}", headers=admin
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "approved"
    again = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=admin,
    )
    assert again.status_code == 409, again.text

    org_id = ctx["organization_id"]
    assert _audit_log_count(org_id, "code.pull_request_blocked") == 2
    assert _audit_log_count(org_id, "code.pull_request_opened") == 1
    assert _audit_count(org_id, "pull_request.blocked") == 2
    assert _audit_count(org_id, "pull_request.created") == 1
    assert _audit_count(org_id, "pull_request.requested") == 3
    assert _audit_count(org_id, "pull_request.failed") == 0


def test_blocked_missing_configuration_is_retryable_after_configuration(
    client, db, demo_accounts, monkeypatch
):
    ctx = _approved_patch(client, db, demo_accounts, monkeypatch, configured=False)
    patch = ctx["patch"]
    fake: FakeGithubClient = ctx["fake"]
    admin = ctx["admin"]

    blocked = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert blocked.status_code == 201, blocked.text
    record = blocked.json()
    assert record["status"] == "blocked"
    assert record["blocked_reason"] == "github_not_configured"
    assert "missing" in record["error"].lower()
    record_id = record["id"]
    assert fake.branch_calls == []
    assert fake.pr_calls == []

    _, approvals_before = _snapshot(patch["id"])
    configure_github(monkeypatch, configured=True)
    opened = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert opened.status_code == 201, opened.text
    pr = opened.json()
    assert pr["id"] == record_id
    assert pr["status"] == "open"
    assert pr["number"] == 42
    assert pr["blocked_reason"] is None
    assert len(fake.branch_calls) == 1
    assert len(fake.pr_calls) == 1

    prs, approvals_after = _snapshot(patch["id"])
    assert len(prs) == 1
    assert [_approval_view(item) for item in approvals_after] == [
        _approval_view(item) for item in approvals_before
    ]


def test_failed_github_creation_is_retryable_in_place(
    client, db, demo_accounts, monkeypatch
):
    ctx = _approved_patch(client, db, demo_accounts, monkeypatch)
    patch = ctx["patch"]
    fake: FakeGithubClient = ctx["fake"]
    admin = ctx["admin"]
    fake.create_pr_error = GithubApiError(502, "GitHub upstream error")

    failed = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert failed.status_code == 422, failed.text
    assert "GitHub rejected the pull request" in failed.json()["error"]["message"]
    prs, approvals_before = _snapshot(patch["id"])
    assert len(prs) == 1
    record_id = prs[0].id
    assert str(prs[0].status) == PullRequestStatus.FAILED
    assert prs[0].number is None and prs[0].url is None
    assert prs[0].blocked_reason is None
    assert "GitHub rejected the pull request" in (prs[0].error or "")
    assert len(fake.pr_calls) == 1
    assert len(fake.branch_calls) == 1

    fake.create_pr_error = None
    opened = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert opened.status_code == 201, opened.text
    pr = opened.json()
    assert pr["id"] == str(record_id)
    assert pr["status"] == "open"
    assert pr["number"] == 42
    assert len(fake.pr_calls) == 2
    assert len(fake.branch_calls) == 2

    rows, approvals_after = _snapshot(patch["id"])
    assert len(rows) == 1
    assert [_approval_view(item) for item in approvals_after] == [
        _approval_view(item) for item in approvals_before
    ]


def test_branch_verification_error_marks_failed_and_is_retryable(
    client, db, demo_accounts, monkeypatch
):
    ctx = _approved_patch(client, db, demo_accounts, monkeypatch)
    patch = ctx["patch"]
    fake: FakeGithubClient = ctx["fake"]
    admin = ctx["admin"]
    fake.branch_exists_error = GithubApiError(500, "GitHub branch API unavailable")

    failed = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert failed.status_code == 422, failed.text
    assert "branch verification failed" in failed.json()["error"]["message"].lower()
    prs, _ = _snapshot(patch["id"])
    assert len(prs) == 1
    record_id = prs[0].id
    assert str(prs[0].status) == PullRequestStatus.FAILED
    assert "branch verification failed" in (prs[0].error or "").lower()
    assert len(fake.branch_calls) == 1
    assert fake.pr_calls == []

    fake.branch_exists_error = None
    fake.branch_exists_result = True
    opened = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert opened.status_code == 201, opened.text
    assert opened.json()["id"] == str(record_id)
    assert opened.json()["status"] == "open"
    assert len(fake.branch_calls) == 2
    assert len(fake.pr_calls) == 1
    rows, _ = _snapshot(patch["id"])
    assert len(rows) == 1


@pytest.mark.parametrize(
    "terminal_status",
    [PullRequestStatus.CLOSED, PullRequestStatus.MERGED],
)
def test_open_or_terminal_pull_request_is_not_reopened_or_duplicated(
    client, db, demo_accounts, monkeypatch, terminal_status
):
    ctx = _approved_patch(client, db, demo_accounts, monkeypatch)
    patch = ctx["patch"]
    fake: FakeGithubClient = ctx["fake"]
    admin = ctx["admin"]

    opened = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert opened.status_code == 201, opened.text
    assert opened.json()["status"] == "open"
    record_id = opened.json()["id"]
    assert len(fake.pr_calls) == 1

    retry_open = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert retry_open.status_code == 409, retry_open.text
    details = retry_open.json()["error"]["details"]
    assert details["status"] == "open"
    assert details["pull_request_id"] == record_id
    assert len(fake.pr_calls) == 1
    assert len(fake.branch_calls) == 1

    with SessionLocal() as session:
        row = session.get(PullRequestRecord, uuid.UUID(record_id))
        row.status = terminal_status
        session.commit()

    retry_terminal = _request_pr(client, admin, patch["id"], head_branch_ready=True)
    assert retry_terminal.status_code == 409, retry_terminal.text
    details = retry_terminal.json()["error"]["details"]
    assert details["status"] == str(terminal_status)
    assert details["pull_request_id"] == record_id
    assert len(fake.pr_calls) == 1
    assert len(fake.branch_calls) == 1

    rows, approvals = _snapshot(patch["id"])
    assert len(rows) == 1
    assert str(rows[0].status) == str(terminal_status)
    assert len(approvals) == 1
    assert str(approvals[0].status) == "approved"


def _client_with_request(monkeypatch, behavior):
    client = GithubAppClient(
        app_id="123",
        private_key=github_private_key_pem(),
        api_base="https://api.github.test",
    )
    calls: list[dict] = []
    monkeypatch.setattr(client, "installation_token", lambda installation_id: "install-token")

    def fake_request(method, path, *, token, json=None):
        calls.append({"method": method, "path": path, "token": token, "json": json})
        return behavior(method, path)

    client._request = fake_request
    return client, calls


def test_branch_exists_encodes_branch_and_handles_missing_branch(monkeypatch):
    client, calls = _client_with_request(monkeypatch, lambda method, path: {})
    assert client.branch_exists(
        193141957,
        owner="acme",
        repo="payments-api",
        branch="release/fix #1",
    ) is True
    assert calls[0]["method"] == "GET"
    assert calls[0]["path"] == "/repos/acme/payments-api/branches/release%2Ffix%20%231"
    assert calls[0]["token"] == "install-token"

    def missing(method, path):
        raise GithubApiError(404, "Not Found")

    missing_client, _ = _client_with_request(monkeypatch, missing)
    assert missing_client.branch_exists(
        1, owner="acme", repo="payments-api", branch="missing"
    ) is False

    def empty_repo(method, path):
        raise GithubApiError(409, "Git Repository is empty.")

    empty_client, _ = _client_with_request(monkeypatch, empty_repo)
    assert empty_client.branch_exists(
        1, owner="acme", repo="payments-api", branch="main"
    ) is False

    def server_error(method, path):
        raise GithubApiError(500, "GitHub down")

    error_client, _ = _client_with_request(monkeypatch, server_error)
    with pytest.raises(GithubApiError) as exc:
        error_client.branch_exists(1, owner="acme", repo="payments-api", branch="main")
    assert exc.value.status_code == 500
