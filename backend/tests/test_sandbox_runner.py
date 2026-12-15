"""Sandbox runner contract tests (local-safe).

The runner client is exercised against ``httpx.MockTransport`` only: no real
network, no containers, no repository code execution. Every failure mode must
fail closed — the job is blocked with an explicit reason and no findings are
produced from a failed dispatch.
"""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from sqlalchemy import select

import app.worker.scan_worker as scan_worker_module
from app.core.config import settings
from app.db.models.code import Finding, Repository, ScanExecution, ScanJob
from app.db.session import SessionLocal
from app.services.scan_execution import SandboxExecutor, SandboxUnavailable
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login

RUNNER_URL = "https://runner.internal"
RUNNER_TOKEN = "runner-token"

RUFF_OUTPUT = json.dumps(
    [
        {
            "code": "F401",
            "message": "`os` imported but unused",
            "filename": "app/main.py",
            "location": {"row": 3, "column": 1},
            "end_location": {"row": 3, "column": 10},
        },
        {
            "code": "E501",
            "message": "Line too long",
            "filename": "app/main.py",
            "location": {"row": 9, "column": 101},
            "end_location": {"row": 9, "column": 130},
        },
    ]
)


def _enable_sandbox(monkeypatch) -> None:
    monkeypatch.setattr(settings, "sandbox_execution_enabled", True, raising=False)
    monkeypatch.setattr(settings, "sandbox_runner_url", RUNNER_URL, raising=False)
    monkeypatch.setattr(settings, "sandbox_runner_token", RUNNER_TOKEN, raising=False)


def _repository(client, demo_accounts, *, full_name="acme/sandboxed", language="python"):
    tokens = login(client, **demo_accounts["admin"])
    headers = auth_header(tokens["access_token"])
    created = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": full_name,
            "description": "Sandbox runner contract",
            "default_branch": "main",
            "language": language,
            "is_demo": False,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json(), headers


def _queued_sandbox_job(
    client, headers, repository: dict, *, scanners: list[str] | None = None
) -> uuid.UUID:
    body: dict = {"mode": "sandbox"}
    if scanners is not None:
        body["scanners"] = scanners
    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json=body,
        headers=headers,
    )
    assert trigger.status_code == 202, trigger.text
    return uuid.UUID(trigger.json()["job"]["id"])


def _with_clone_url(repository_id: uuid.UUID, clone_url: str | None) -> None:
    with SessionLocal() as session:
        repo = session.get(Repository, repository_id)
        repo.clone_url = clone_url
        session.commit()


def _get_job(job_id: uuid.UUID) -> ScanJob:
    with SessionLocal() as session:
        return session.get(ScanJob, job_id)


def _job_ids_by_status(status: str) -> list[uuid.UUID]:
    with SessionLocal() as session:
        return [
            job.id
            for job in session.execute(select(ScanJob).where(ScanJob.status == status)).scalars()
        ]


def _fake_runner(seen: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "runs": [
                    {
                        "scanner": "ruff",
                        "status": "succeeded",
                        "exit_code": 0,
                        "duration_ms": 811,
                        "scanner_version": "ruff 0.5.1",
                        "output": RUFF_OUTPUT,
                        "workspace_paths": ["pyproject.toml", "requirements.txt", "app/main.py"],
                    }
                ]
            },
        )

    return handler


def test_preflight_failures_are_explicit(client, demo_accounts, db, monkeypatch):
    repository, _ = _repository(client, demo_accounts)
    repo_id = uuid.UUID(repository["id"])

    with pytest.raises(SandboxUnavailable) as exc:
        SandboxExecutor(RUNNER_URL, RUNNER_TOKEN).execute(db, None, Repository())  # type: ignore[arg-type]
    assert exc.value.reason == "sandbox_disabled"

    _enable_sandbox(monkeypatch)
    with pytest.raises(SandboxUnavailable) as exc:
        SandboxExecutor(None, RUNNER_TOKEN).execute(db, None, Repository())  # type: ignore[arg-type]
    assert exc.value.reason == "sandbox_not_configured"

    with pytest.raises(SandboxUnavailable) as exc:
        SandboxExecutor(RUNNER_URL, None).execute(db, None, Repository())  # type: ignore[arg-type]
    assert exc.value.reason == "runner_token_missing"

    _with_clone_url(repo_id, None)
    admin_headers = auth_header(login(client, **demo_accounts["admin"])["access_token"])
    job = _get_job(_queued_sandbox_job(client, admin_headers, repository))
    repository_row = db.get(Repository, repo_id)
    with pytest.raises(SandboxUnavailable) as exc:
        SandboxExecutor(RUNNER_URL, RUNNER_TOKEN).execute(db, job, repository_row)
    assert exc.value.reason == "repository_not_clonable"

    _with_clone_url(repo_id, "https://github.com/acme/sandboxed.git")
    db.expire_all()
    repository_row = db.get(Repository, repo_id)
    repository_row.language = "cobol"
    db.commit()
    with pytest.raises(SandboxUnavailable) as exc:
        SandboxExecutor(RUNNER_URL, RUNNER_TOKEN).execute(db, job, repository_row)
    assert exc.value.reason == "no_scanners_for_language"


def test_runner_roundtrip_ingests_versions_and_manifests(client, demo_accounts, db, monkeypatch):
    _enable_sandbox(monkeypatch)
    seen: list[httpx.Request] = []
    repository, headers = _repository(client, demo_accounts)
    repo_id = uuid.UUID(repository["id"])
    _with_clone_url(repo_id, "https://github.com/acme/sandboxed.git")
    job_id = _queued_sandbox_job(client, headers, repository, scanners=["ruff"])

    executor = SandboxExecutor(RUNNER_URL, RUNNER_TOKEN, transport=httpx.MockTransport(_fake_runner(seen)))
    job = _get_job(job_id)
    repository_row = db.get(Repository, repo_id)
    result = executor.execute(db, job, repository_row)
    db.commit()

    assert result.findings_created == 2
    assert result.findings_updated == 0

    with SessionLocal() as session:
        executions = list(
            session.execute(
                select(ScanExecution).where(ScanExecution.scan_job_id == job_id)
            ).scalars()
        )
        assert len(executions) == 1
        execution = executions[0]
        assert execution.scanner == "ruff"
        assert str(execution.status) == "succeeded"
        assert execution.scanner_version == "ruff 0.5.1"
        assert execution.result_count == 2
        assert execution.exit_code == 0
        repo = session.get(Repository, repo_id)
        assert repo.detected_manifests == ["pyproject.toml", "requirements.txt"]
        findings = list(session.execute(select(Finding).where(Finding.repository_id == repo_id)).scalars())
        assert len(findings) == 2
        assert all(not finding.is_demo for finding in findings)

    # The dispatch carried authentication and the documented limits.
    assert len(seen) == 1
    request = seen[0]
    assert request.url.path == "/v1/scan"
    assert request.headers["Authorization"] == f"Bearer {RUNNER_TOKEN}"
    body = json.loads(request.content)
    assert body["limits"]["network_disabled"] is True
    assert body["image"] == settings.sandbox_image
    assert body["repository"]["clone_url"].endswith("sandboxed.git")
    assert [scanner["key"] for scanner in body["scanners"]] == ["ruff"]


@pytest.mark.parametrize(
    ("handler_kind", "expected_reason"),
    [
        ("http_500", "runner_error"),
        ("unreachable", "runner_unreachable"),
        ("invalid_body", "runner_response_invalid"),
    ],
)
def test_worker_fails_closed_on_runner_failures(
    client, demo_accounts, monkeypatch, handler_kind, expected_reason
):
    _enable_sandbox(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        if handler_kind == "http_500":
            return httpx.Response(500, text="container runtime exploded")
        if handler_kind == "unreachable":
            raise httpx.ConnectError("connection refused")
        return httpx.Response(200, json={"unexpected": "shape"})

    monkeypatch.setattr(
        scan_worker_module,
        "executor_for",
        lambda mode: SandboxExecutor(RUNNER_URL, RUNNER_TOKEN, transport=httpx.MockTransport(handler)),
    )

    repository, headers = _repository(client, demo_accounts)
    repo_id = uuid.UUID(repository["id"])
    _with_clone_url(repo_id, "https://github.com/acme/sandboxed.git")
    _queued_sandbox_job(client, headers, repository)

    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass

    blocked = _job_ids_by_status("blocked")
    assert len(blocked) == 1
    job = _get_job(blocked[0])
    assert job.blocked_reason == expected_reason

    with SessionLocal() as session:
        executions = list(
            session.execute(
                select(ScanExecution).where(ScanExecution.scan_job_id == blocked[0])
            ).scalars()
        )
        findings = list(session.execute(select(Finding).where(Finding.repository_id == repo_id)).scalars())
    assert executions == []
    assert findings == []


def test_successful_but_unnormalized_output_is_recorded_honestly(
    client, demo_accounts, db, monkeypatch
):
    """A run that succeeded but has no normalizer must not fake findings."""
    _enable_sandbox(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "runs": [
                    {
                        "scanner": "tsc",
                        "status": "succeeded",
                        "exit_code": 2,
                        "duration_ms": 4210,
                        "scanner_version": "tsc 5.4.5",
                        "output": "src/index.ts(8,24): error TS2304: Cannot find name 'x'.",
                    }
                ]
            },
        )

    repository, headers = _repository(client, demo_accounts)
    repo_id = uuid.UUID(repository["id"])
    _with_clone_url(repo_id, "https://github.com/acme/sandboxed.git")
    job_id = _queued_sandbox_job(client, headers, repository)

    executor = SandboxExecutor(RUNNER_URL, RUNNER_TOKEN, transport=httpx.MockTransport(handler))
    result = executor.execute(db, _get_job(job_id), db.get(Repository, repo_id))
    db.commit()

    assert result.findings_created == 0
    (execution,) = result.executions
    assert str(execution.status) == "succeeded"
    assert execution.result_count == 0
    assert "not ingested" in (execution.error or "")
