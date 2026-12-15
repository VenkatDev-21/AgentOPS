"""Regression tests for audit finding F5 (org-scoped artifact storage).

Storage is opt-in via CODE_ARTIFACT_DIR; every read resolves inside the
configured root, tenant checks run before any byte is served and retention
purges expired files.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.errors import UnprocessableError
from app.core.timeutils import utcnow
from app.db.models.code import CodeArtifact, Repository
from app.db.session import SessionLocal
from app.services.artifact_service import ArtifactStore, safe_artifact_name
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


@pytest.fixture()
def artifact_root(tmp_path, monkeypatch):
    root = tmp_path / "artifacts"
    monkeypatch.setattr(settings, "code_artifact_dir", str(root))
    return root


def _scan_demo_repository(client, demo_accounts) -> dict:
    headers = _headers(client, demo_accounts)
    created = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/artifacts",
            "description": "Synthetic repository used by the demo",
            "default_branch": "main",
            "language": "python",
            "is_demo": True,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    repository = created.json()
    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "demo_fixture"},
        headers=headers,
    )
    assert trigger.status_code == 202, trigger.text
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass
    return repository


def test_storage_disabled_by_default(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    capabilities = client.get("/api/v1/code/capabilities", headers=headers).json()
    assert capabilities["artifact_storage"] is False

    repository = _scan_demo_repository(client, demo_accounts)
    scans = client.get(
        f"/api/v1/code/repositories/{repository['id']}/scans", headers=headers
    ).json()
    artifacts = client.get(
        f"/api/v1/code/scans/{scans['items'][0]['id']}/artifacts", headers=headers
    )
    assert artifacts.status_code == 200, artifacts.text
    assert artifacts.json() == []


def test_scan_stores_artifacts_and_download_works(client, demo_accounts, artifact_root):
    headers = _headers(client, demo_accounts)
    repository = _scan_demo_repository(client, demo_accounts)
    scans = client.get(
        f"/api/v1/code/repositories/{repository['id']}/scans", headers=headers
    ).json()
    job_id = scans["items"][0]["id"]

    listed = client.get(f"/api/v1/code/scans/{job_id}/artifacts", headers=headers)
    assert listed.status_code == 200, listed.text
    artifacts = listed.json()
    names = {item["name"] for item in artifacts}
    assert "summary.json" in names
    assert any(name.endswith("-raw-output.txt") for name in names)
    assert all(item["sha256"] and item["size_bytes"] > 0 for item in artifacts)

    summary_artifact = next(item for item in artifacts if item["name"] == "summary.json")
    download = client.get(f"/api/v1/code/artifacts/{summary_artifact['id']}", headers=headers)
    assert download.status_code == 200, download.text
    assert b"findings_created" in download.content

    # The file really lives under {root}/{org}/{job}/.
    stored = list(artifact_root.rglob("summary.json"))
    assert len(stored) == 1
    assert artifact_root in stored[0].parents


def test_artifact_path_traversal_is_refused(client, demo_accounts, artifact_root):
    headers = _headers(client, demo_accounts)
    _scan_demo_repository(client, demo_accounts)

    with SessionLocal() as session:
        repo_row = (
            session.execute(select(Repository).where(Repository.full_name == "acme/artifacts"))
            .scalars()
            .one()
        )
        planted = Path(artifact_root.parent / "outside.txt")
        planted.write_text("secret", encoding="utf-8")
        artifact = CodeArtifact(
            organization_id=repo_row.organization_id,
            repository_id=repo_row.id,
            scan_job_id=None,
            kind="scanner_output",
            name="outside.txt",
            path="../outside.txt",
            sha256="0" * 64,
            size_bytes=6,
        )
        session.add(artifact)
        session.commit()
        artifact_id = artifact.id

    refused = client.get(f"/api/v1/code/artifacts/{artifact_id}", headers=headers)
    assert refused.status_code == 403, refused.text
    assert planted.read_text(encoding="utf-8") == "secret"


def test_safe_artifact_name_never_escapes():
    assert "/" not in safe_artifact_name("../../etc/passwd")
    assert "\\" not in safe_artifact_name("..\\..\\windows\\system32")
    assert safe_artifact_name("..") == "artifact"
    assert safe_artifact_name("   ") == "artifact"
    assert safe_artifact_name("summary.json") == "summary.json"


def test_oversize_artifact_is_rejected(client, demo_accounts, artifact_root, monkeypatch):
    monkeypatch.setattr(settings, "code_artifact_max_bytes", 16)
    _scan_demo_repository(client, demo_accounts)

    with SessionLocal() as session:
        repo_row = (
            session.execute(select(Repository).where(Repository.full_name == "acme/artifacts"))
            .scalars()
            .one()
        )
        store = ArtifactStore(session)

        with pytest.raises(UnprocessableError):
            store.store_text(
                organization_id=repo_row.organization_id,
                repository_id=repo_row.id,
                scan_job_id=None,
                kind="scanner_output",
                name="too-big.txt",
                content="x" * 32,
            )


def test_purge_expired_removes_files_and_rows(client, demo_accounts, artifact_root):
    _scan_demo_repository(client, demo_accounts)

    with SessionLocal() as session:
        repo_row = (
            session.execute(select(Repository).where(Repository.full_name == "acme/artifacts"))
            .scalars()
            .one()
        )
        store = ArtifactStore(session)
        artifact = store.store_text(
            organization_id=repo_row.organization_id,
            repository_id=repo_row.id,
            scan_job_id=None,
            kind="scanner_output",
            name="old-output.txt",
            content="stale",
        )
        assert artifact is not None
        artifact.created_at = utcnow() - timedelta(days=40)
        session.commit()
        artifact_id = artifact.id

        removed = store.purge_expired()
        assert removed >= 1
        assert session.get(CodeArtifact, artifact_id) is None

    stored = list(artifact_root.rglob("old-output.txt"))
    assert stored == []
