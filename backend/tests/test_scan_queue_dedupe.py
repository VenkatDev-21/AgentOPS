"""Regression tests for scan-queue deduplication (audit finding F1).

Before the fix, re-triggering a scan inside the five-minute dedupe bucket
*after* the previous job reached a terminal state violated
``uq_scan_job_dedupe`` and surfaced as HTTP 500. These tests pin the contract:

* a terminal job releases its dedupe slot, so a re-scan always succeeds;
* repeat triggers while a job is queued/running still collapse onto it;
* a lost race against the unique constraint resolves into a dedupe hit or a
  retried insert instead of an error.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.db.models.code import Repository, ScanJob
from app.db.models.enums import ScanJobStatus
from app.db.session import SessionLocal
from app.repositories.code_intelligence import ScanJobRepository
from app.services.scan_execution import job_dedupe_key
from app.services.scan_queue import _build_job, _insert, enqueue_scan, scanners_for
from tests.conftest import auth_header, login

FROZEN = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)


def _admin_headers(client, demo_accounts) -> dict[str, str]:
    tokens = login(client, **demo_accounts["admin"])
    return auth_header(tokens["access_token"])


def _create_demo_repository(client, headers) -> str:
    response = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/dedupe-lab",
            "description": "Dedupe regression repository",
            "default_branch": "main",
            "language": "python",
            "is_demo": True,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _enqueue(repository_id: str, **kwargs) -> tuple[str, bool]:
    kwargs.setdefault("mode", "demo_fixture")
    with SessionLocal() as db:
        repository = db.get(Repository, uuid.UUID(repository_id))
        assert repository is not None
        job, deduplicated = enqueue_scan(db, repository, now=FROZEN, **kwargs)
        db.commit()
        assert job is not None
        return str(job.id), deduplicated


def _finish(job_id: str, status: ScanJobStatus) -> None:
    with SessionLocal() as db:
        job = db.get(ScanJob, uuid.UUID(job_id))
        assert job is not None
        job.status = status
        job.finished_at = FROZEN
        if status == ScanJobStatus.FAILED:
            job.error = "fixture failure"
        db.commit()


def test_rescan_after_succeeded_job_same_bucket(client, demo_accounts):
    repository_id = _create_demo_repository(client, _admin_headers(client, demo_accounts))
    first_id, first_dedup = _enqueue(repository_id)
    assert first_dedup is False
    _finish(first_id, ScanJobStatus.SUCCEEDED)

    second_id, second_dedup = _enqueue(repository_id)

    assert second_dedup is False, "a finished job must not deduplicate a re-scan"
    assert second_id != first_id
    with SessionLocal() as db:
        first = db.get(ScanJob, uuid.UUID(first_id))
        second = db.get(ScanJob, uuid.UUID(second_id))
        assert str(first.status) == "succeeded"
        assert str(second.status) == "queued"
        assert second.dedupe_key is not None


def test_rescan_after_failed_job_same_bucket(client, demo_accounts):
    repository_id = _create_demo_repository(client, _admin_headers(client, demo_accounts))
    first_id, _ = _enqueue(repository_id)
    _finish(first_id, ScanJobStatus.FAILED)

    second_id, dedup = _enqueue(repository_id)

    assert dedup is False
    assert second_id != first_id


def test_rescan_after_blocked_job_same_bucket(client, demo_accounts):
    repository_id = _create_demo_repository(client, _admin_headers(client, demo_accounts))
    first_id, _ = _enqueue(repository_id, mode="sandbox")
    with SessionLocal() as db:
        first = db.get(ScanJob, uuid.UUID(first_id))
        assert str(first.status) == "blocked"

    second_id, dedup = _enqueue(repository_id, mode="sandbox")

    assert dedup is False
    assert second_id != first_id


def test_repeat_trigger_while_active_is_still_deduplicated(client, demo_accounts):
    repository_id = _create_demo_repository(client, _admin_headers(client, demo_accounts))
    first_id, _ = _enqueue(repository_id)

    second_id, dedup = _enqueue(repository_id)

    assert dedup is True
    assert second_id == first_id


def test_constraint_race_resolves_without_error(client, demo_accounts):
    """A request that raced past the pre-check must not explode.

    Simulates the interleaving where another transaction re-inserted the
    terminal job's key after the pre-check ran: the SAVEPOINT-backed insert
    resolves the collision by releasing the terminal slot and retrying.
    """
    repository_id = _create_demo_repository(client, _admin_headers(client, demo_accounts))
    first_id, _ = _enqueue(repository_id)
    _finish(first_id, ScanJobStatus.SUCCEEDED)

    bucket = int(FROZEN.timestamp()) // 300
    with SessionLocal() as db:
        repository = db.get(Repository, uuid.UUID(repository_id))
        selected = scanners_for(repository)
        key = f"{job_dedupe_key(repository.id, 'main', None, 'demo_fixture', selected)}:{bucket}"
        job = _build_job(
            db,
            repository,
            dedupe_key=key,
            trigger="manual",
            mode="demo_fixture",
            branch="main",
            commit_sha=None,
            scanners=selected,
            requested_by_id=None,
            allow_blocked=True,
            timestamp=FROZEN,
        )
        created, dedup = _insert(db, ScanJobRepository(db), repository, job, key)
        db.commit()

    assert dedup is False
    assert str(created.id) != first_id
    with SessionLocal() as db:
        first = db.get(ScanJob, uuid.UUID(first_id))
        assert first.dedupe_key is None, "the terminal job's slot must be released"
