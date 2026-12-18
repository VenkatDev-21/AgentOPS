"""Push webhook and scan-queue contract tests (offline only).

A webhook acknowledgement is not a scan result. These tests assert that a
push is recorded separately from the scan job it may create: queued jobs are
never reported as succeeded, deduplicated pushes reuse the active job, ignored
pushes create nothing, and an unavailable sandbox produces a blocked job with
an explicit audit record.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

import app.services.scan_queue as scan_queue_module
from app.db.models.code import (
    RepositoryAuditEvent,
    ScanExecution,
    ScanJob,
    WebhookEvent,
)
from app.db.models.enums import (
    RepositoryStatus,
    ScanJobStatus,
    ScanTrigger,
    WebhookStatus,
)
from app.services.code_capabilities import capabilities
from tests.conftest import auth_header, login
from tests.github_test_utils import (
    admin_user,
    configure_github,
    configure_sandbox,
    seed_installation,
    seed_repository,
    signed_webhook,
)

SECRET = "whsec_test_only"
COMMIT = "a" * 40


def _push_payload(
    full_name: str = "acme/payments-api",
    *,
    ref: str = "refs/heads/main",
    after: str = COMMIT,
) -> dict:
    owner, name = full_name.split("/", 1)
    return {
        "ref": ref,
        "before": "0" * 40,
        "after": after,
        "repository": {
            "id": 1001,
            "full_name": full_name,
            "name": name,
            "owner": {"login": owner, "id": 1},
            "default_branch": "main",
            "private": True,
            "html_url": f"https://github.com/{full_name}",
            "clone_url": f"https://github.com/{full_name}.git",
        },
        "installation": {"id": 193141957},
        "pusher": {"name": "test-user"},
    }


def _post_push(
    client, payload: dict, delivery_id: str, *, event: str = "push"
) -> dict:
    body, signature = signed_webhook(payload, SECRET)
    response = client.post(
        "/api/v1/code/github/webhook",
        content=body,
        headers={
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": signature,
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _audits(db, org_id, action: str) -> list[RepositoryAuditEvent]:
    db.expire_all()
    return list(
        db.execute(
            select(RepositoryAuditEvent).where(
                RepositoryAuditEvent.organization_id == org_id,
                RepositoryAuditEvent.action == action,
            )
        )
        .scalars()
        .all()
    )


def _webhook(db, delivery_id: str) -> WebhookEvent:
    db.expire_all()
    return db.execute(
        select(WebhookEvent).where(WebhookEvent.delivery_id == delivery_id)
    ).scalars().one()


def _seed(db, demo_accounts):
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    repository = seed_repository(
        db,
        organization_id=admin.organization_id,
        installation_uuid=installation.id,
        github_repo_id=1001,
        status=RepositoryStatus.ACTIVE,
        scan_enabled=True,
    )
    return admin, installation, repository


def test_registered_push_acknowledges_webhook_and_queues_scan_separately(
    client, db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch, webhook_secret=SECRET)
    configure_sandbox(monkeypatch)
    admin, _, repository = _seed(db, demo_accounts)

    ack = _post_push(client, _push_payload(), "push-queued-1")
    assert ack["status"] == "processed"
    assert ack["event"] == "push"

    record = _webhook(db, "push-queued-1")
    assert record.status == WebhookStatus.PROCESSED
    assert record.organization_id == admin.organization_id
    assert "queued" in (record.error or "")
    assert "No scan has run yet" in (record.error or "")
    assert "succeeded" not in (record.error or "").lower()

    jobs = list(db.execute(select(ScanJob)).scalars().all())
    assert len(jobs) == 1
    job = jobs[0]
    assert job.repository_id == repository.id
    assert job.status == ScanJobStatus.QUEUED
    assert job.trigger == ScanTrigger.WEBHOOK
    assert job.branch == "main"
    assert job.commit_sha == COMMIT
    assert job.blocked_reason is None
    assert job.finished_at is None

    executions = list(
        db.execute(select(ScanExecution).where(ScanExecution.scan_job_id == job.id)).scalars()
    )
    assert executions == []

    queued_audits = _audits(db, admin.organization_id, "scan.queued")
    assert len(queued_audits) == 1
    assert queued_audits[0].entity_id == str(job.id)
    assert queued_audits[0].actor_label == "github-webhook"
    assert queued_audits[0].data["status"] == "queued"
    assert queued_audits[0].data["branch"] == "main"
    assert _audits(db, admin.organization_id, "scan.blocked") == []

    # The API reports the queued job as queued, not succeeded.
    headers = auth_header(
        login(client, **demo_accounts["admin"])["access_token"]
    )
    detail = client.get(f"/api/v1/code/scans/{job.id}", headers=headers)
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["status"] == "queued"
    assert payload["finished_at"] is None
    assert payload["executions"] == []
    assert payload["findings_created"] == 0


def test_duplicate_push_reuses_active_job_and_audits_deduplicated(
    client, db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch, webhook_secret=SECRET)
    configure_sandbox(monkeypatch)
    fixed = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(scan_queue_module, "utcnow", lambda: fixed)
    admin, _, _ = _seed(db, demo_accounts)

    first = _post_push(client, _push_payload(), "push-dedupe-1")
    second = _post_push(client, _push_payload(), "push-dedupe-2")
    assert first["status"] == "processed"
    assert second["status"] == "processed"

    jobs = list(db.execute(select(ScanJob)).scalars().all())
    assert len(jobs) == 1
    job = jobs[0]
    assert job.status == ScanJobStatus.QUEUED

    first_record = _webhook(db, "push-dedupe-1")
    second_record = _webhook(db, "push-dedupe-2")
    assert first_record.status == WebhookStatus.PROCESSED
    assert second_record.status == WebhookStatus.PROCESSED
    assert "reusing active scan job" in (second_record.error or "")
    assert "queued" in (second_record.error or "")
    assert "succeeded" not in (second_record.error or "").lower()

    assert len(_audits(db, admin.organization_id, "scan.queued")) == 1
    deduped = _audits(db, admin.organization_id, "scan.deduplicated")
    assert len(deduped) == 1
    assert deduped[0].entity_id == str(job.id)
    assert deduped[0].data["status"] == "queued"
    assert _audits(db, admin.organization_id, "scan.blocked") == []
    assert db.execute(select(func.count(ScanExecution.id))).scalar_one() == 0


def test_push_to_unregistered_repository_is_ignored_without_scan(
    client, db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch, webhook_secret=SECRET)
    configure_sandbox(monkeypatch)
    admin, _, _ = _seed(db, demo_accounts)

    ack = _post_push(
        client,
        _push_payload("acme/not-registered", after="b" * 40),
        "push-unregistered",
    )
    assert ack["status"] == "ignored"

    record = _webhook(db, "push-unregistered")
    assert record.status == WebhookStatus.IGNORED
    assert "not registered or scanning is disabled" in (record.error or "")
    assert db.execute(select(func.count(ScanJob.id))).scalar_one() == 0
    for action in ("scan.queued", "scan.blocked", "scan.deduplicated"):
        assert _audits(db, admin.organization_id, action) == []


def test_push_without_a_known_installation_is_ignored(client, db, demo_accounts, monkeypatch):
    configure_github(monkeypatch, webhook_secret=SECRET)
    configure_sandbox(monkeypatch)
    _seed(db, demo_accounts)

    payload = _push_payload()
    payload["installation"] = {"id": 424242}
    ack = _post_push(client, payload, "push-unknown-installation")
    assert ack["status"] == "ignored"

    record = _webhook(db, "push-unknown-installation")
    assert record.status == WebhookStatus.IGNORED
    assert record.organization_id is None
    assert "No organization owns this installation" in (record.error or "")
    assert db.execute(select(func.count(ScanJob.id))).scalar_one() == 0


@pytest.mark.parametrize(
    ("status", "scan_enabled"),
    [
        (RepositoryStatus.PAUSED, True),
        (RepositoryStatus.ACTIVE, False),
        (RepositoryStatus.DISCONNECTED, True),
    ],
)
def test_push_to_inactive_or_disabled_repository_is_ignored(
    client, db, demo_accounts, monkeypatch, status, scan_enabled
):
    configure_github(monkeypatch, webhook_secret=SECRET)
    configure_sandbox(monkeypatch)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    seed_repository(
        db,
        organization_id=admin.organization_id,
        installation_uuid=installation.id,
        github_repo_id=1001,
        status=status,
        scan_enabled=scan_enabled,
    )

    delivery_id = f"push-ignored-{status}-{scan_enabled}"
    ack = _post_push(client, _push_payload(), delivery_id)
    assert ack["status"] == "ignored"

    record = _webhook(db, delivery_id)
    assert record.status == WebhookStatus.IGNORED
    assert "not registered or scanning is disabled" in (record.error or "")
    assert db.execute(select(func.count(ScanJob.id))).scalar_one() == 0
    assert _audits(db, admin.organization_id, "scan.queued") == []
    assert _audits(db, admin.organization_id, "scan.blocked") == []


def test_push_for_non_branch_ref_is_ignored(client, db, demo_accounts, monkeypatch):
    configure_github(monkeypatch, webhook_secret=SECRET)
    configure_sandbox(monkeypatch)
    admin, _, _ = _seed(db, demo_accounts)

    ack = _post_push(
        client,
        _push_payload(ref="refs/tags/v1.0.0"),
        "push-tag-1",
    )
    assert ack["status"] == "ignored"
    record = _webhook(db, "push-tag-1")
    assert record.status == WebhookStatus.IGNORED
    assert "Not a branch push" in (record.error or "")
    assert db.execute(select(func.count(ScanJob.id))).scalar_one() == 0
    assert _audits(db, admin.organization_id, "scan.queued") == []


@pytest.mark.parametrize(
    ("enabled", "url", "token", "capability_fragment"),
    [
        (False, "https://sandbox.test", "runner-token", "SANDBOX_EXECUTION_ENABLED is false"),
        (True, None, "runner-token", "SANDBOX_RUNNER_URL is not set"),
        (True, "https://sandbox.test", None, "SANDBOX_RUNNER_TOKEN is not set"),
    ],
)
def test_push_with_unavailable_runner_records_blocked_job_and_audit(
    client,
    db,
    demo_accounts,
    monkeypatch,
    enabled,
    url,
    token,
    capability_fragment,
):
    configure_github(monkeypatch, webhook_secret=SECRET)
    configure_sandbox(monkeypatch, enabled=enabled, url=url, token=token)
    admin, _, repository = _seed(db, demo_accounts)

    delivery_id = f"push-blocked-{enabled}-{bool(url)}-{bool(token)}"
    ack = _post_push(client, _push_payload(), delivery_id)
    # The webhook is acknowledged independently from the blocked scan.
    assert ack["status"] == "processed"

    record = _webhook(db, delivery_id)
    assert record.status == WebhookStatus.PROCESSED
    assert "scan blocked (sandbox_not_configured)" in (record.error or "")
    assert "No scan was executed" in (record.error or "")

    jobs = list(db.execute(select(ScanJob)).scalars().all())
    assert len(jobs) == 1
    job = jobs[0]
    assert job.status == ScanJobStatus.BLOCKED
    assert job.status != ScanJobStatus.SUCCEEDED
    assert job.blocked_reason == "sandbox_not_configured"
    assert job.finished_at is not None
    assert job.started_at is None
    assert "SANDBOX_RUNNER_URL" in (job.error or "")
    assert "SANDBOX_RUNNER_TOKEN" in (job.error or "")
    assert db.execute(select(func.count(ScanExecution.id))).scalar_one() == 0

    blocked = _audits(db, admin.organization_id, "scan.blocked")
    assert len(blocked) == 1
    assert blocked[0].entity_id == str(job.id)
    assert blocked[0].repository_id == repository.id
    assert blocked[0].data["reason"] == "sandbox_not_configured"
    assert blocked[0].data["branch"] == "main"
    assert _audits(db, admin.organization_id, "scan.queued") == []

    state = capabilities()
    assert state.sandbox_execution is False
    assert capability_fragment in state.sandbox_reason
    assert "does not generate diffs or push branches" in state.pull_request_reason
