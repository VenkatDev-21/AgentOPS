"""Regression tests for audit finding F7 (org-scoped audit event coverage).

The repository audit trail must capture the full code-intelligence lifecycle,
including worker-side events that have no acting user.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.code import Repository, RepositoryAuditEvent, ScanJob
from app.db.models.enums import ScanJobStatus
from app.db.session import SessionLocal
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


def _scanned_repository(client, demo_accounts) -> tuple[dict, dict[str, str]]:
    headers = _headers(client, demo_accounts)
    response = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/audit-trail",
            "description": "Synthetic repository used by the demo",
            "default_branch": "main",
            "language": "python",
            "is_demo": True,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    repository = response.json()
    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "demo_fixture"},
        headers=headers,
    )
    assert trigger.status_code == 202, trigger.text
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass
    return repository, headers


def _events() -> list[RepositoryAuditEvent]:
    with SessionLocal() as session:
        return list(session.execute(select(RepositoryAuditEvent)).scalars().all())


def test_scan_lifecycle_writes_org_scoped_events(client, demo_accounts):
    repository, _ = _scanned_repository(client, demo_accounts)

    events = _events()
    actions = {event.action for event in events}
    assert {"scan.queued", "scan.started", "scan.succeeded"} <= actions

    succeeded = [event for event in events if event.action == "scan.succeeded"]
    assert succeeded, "no scan.succeeded event"
    data = succeeded[0].data
    assert data["findings_created"] > 0
    assert data["duplicates"] == data["findings_updated"]
    assert data["is_demo"] is True
    # Worker-side events have no acting user and say so.
    assert succeeded[0].actor_id is None
    assert succeeded[0].actor_label.startswith("worker:")

    # Every event belongs to the repository's organization.
    with SessionLocal() as session:
        repo_row = session.get(Repository, uuid.UUID(repository["id"]))
        assert {event.organization_id for event in events} == {repo_row.organization_id}


def test_worker_blocked_scan_is_audited(client, demo_accounts):
    repository, headers = _scanned_repository(client, demo_accounts)
    scans = client.get(
        f"/api/v1/code/repositories/{repository['id']}/scans", headers=headers
    ).json()
    job_id = uuid.UUID(scans["items"][0]["id"])

    # Re-queue a succeeded job in sandbox mode: the executor must refuse and
    # the worker must record the refusal in the audit trail.
    with SessionLocal() as session:
        job = session.get(ScanJob, job_id)
        job.execution_mode = "sandbox"
        job.status = ScanJobStatus.QUEUED
        job.dedupe_key = None
        session.commit()
    with SessionLocal() as session:
        run_once(session, "pytest-worker")

    blocked = [event for event in _events() if event.action == "scan.blocked"]
    assert blocked, "worker did not audit the blocked scan"
    assert blocked[-1].data["reason"] == "sandbox_disabled"
    assert blocked[-1].actor_id is None


def test_finding_patch_and_pull_request_events(client, demo_accounts):
    repository, admin = _scanned_repository(client, demo_accounts)
    findings = client.get(
        "/api/v1/code/findings", params={"repository_id": repository["id"]}, headers=admin
    ).json()
    finding_id = findings["items"][0]["id"]

    updated = client.patch(
        f"/api/v1/code/findings/{finding_id}", json={"status": "triaged"}, headers=admin
    )
    assert updated.status_code == 200, updated.text

    investigation = client.post(
        f"/api/v1/code/findings/{finding_id}/investigate", json={}, headers=admin
    )
    assert investigation.status_code == 200, investigation.text

    patch = client.post(
        f"/api/v1/code/findings/{finding_id}/patches",
        json={"title": "Use typing.Any", "diff": DEMO_DIFF},
        headers=admin,
    )
    assert patch.status_code == 201, patch.text
    patch_id = patch.json()["id"]

    validated = client.post(f"/api/v1/code/patches/{patch_id}/validate", headers=admin)
    assert validated.status_code == 200, validated.text

    # A second person must approve (the author cannot).
    engineer = _headers(client, demo_accounts, "engineer")
    decision = client.post(
        f"/api/v1/code/patches/{patch_id}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=engineer,
    )
    assert decision.status_code == 200, decision.text

    blocked_pr = client.post(
        f"/api/v1/code/patches/{patch_id}/pull-request",
        json={"head_branch_ready": False},
        headers=engineer,
    )
    assert blocked_pr.status_code == 201, blocked_pr.text
    assert blocked_pr.json()["status"] == "blocked"

    actions = {event.action for event in _events()}
    assert {
        "finding.updated",
        "investigation.started",
        "investigation.completed",
        "patch.submitted",
        "patch.validated",
        "patch.approved",
        "pull_request.requested",
        "pull_request.blocked",
    } <= actions
