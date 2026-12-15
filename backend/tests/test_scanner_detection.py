"""Scanner registry honesty and language/manifest detection.

Covers: pure path-based detection (manifests, languages, registry coverage
gaps), the honest scanner catalog (availability only with a configured runner)
and the promise that demo fixtures never carry a scanner version.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.code import Repository, ScanExecution
from app.db.session import SessionLocal
from app.scanners.detect import detect_from_paths
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login


def test_detects_python_project():
    result = detect_from_paths(
        [
            "pyproject.toml",
            "requirements.txt",
            "requirements-dev.txt",
            "app/main.py",
            "tests/test_app.py",
            "README.md",
        ]
    )
    assert result.languages == ("python",)
    assert set(result.manifests) == {
        "pyproject.toml",
        "requirements.txt",
        "requirements-dev.txt",
    }
    assert {"ruff", "bandit", "pytest", "pip-audit", "pyright"} <= set(result.scanners)
    assert result.uncovered_languages == ()


def test_detects_typescript_javascript_and_reports_uncovered_languages():
    node = detect_from_paths(["package.json", "tsconfig.json", "src/index.ts", "server.js"])
    # Languages are ordered by first evidence: package.json is listed first.
    assert node.languages == ("javascript", "typescript")
    assert {"eslint", "tsc", "vitest", "npm-audit"} <= set(node.scanners)
    assert node.uncovered_languages == ()

    go = detect_from_paths(["go.mod", "cmd/server/main.go"])
    assert go.languages == ("go",)
    assert go.scanners == ()
    # A detected language without scanner coverage is reported, not hidden.
    assert go.uncovered_languages == ("go",)


def test_detection_is_tolerant_of_noise():
    result = detect_from_paths(
        ["", "dir/", "./app\\main.py", "package.json", ".\\src\\x.tsx", "docs/readme.md"]
    )
    assert "python" in result.languages
    assert "typescript" in result.languages
    assert "javascript" in result.languages
    assert "package.json" in result.manifests
    assert "docs/readme.md" not in result.manifests


def test_scanner_catalog_reports_honest_status(client, demo_accounts):
    tokens = login(client, **demo_accounts["admin"])
    response = client.get(
        "/api/v1/code/scanners", headers=auth_header(tokens["access_token"])
    )
    assert response.status_code == 200
    catalog = {item["key"]: item for item in response.json()}

    ruff = catalog["ruff"]
    assert ruff["version_command"] == ["ruff", "--version"]
    # No isolated runner is configured in this environment: nothing may claim
    # it can really execute ruff.
    assert ruff["available"] is False
    assert ruff["demo_fixture"] is True

    assert catalog["pytest"]["demo_fixture"] is False
    assert catalog["npm-audit"]["available"] is False
    assert catalog["npm-audit"]["version_command"] == ["npm", "--version"]


def test_repository_exposes_detected_manifests(client, demo_accounts, db):
    tokens = login(client, **demo_accounts["admin"])
    headers = auth_header(tokens["access_token"])
    created = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/manifests",
            "description": "Detection exposure",
            "default_branch": "main",
            "language": "python",
            "is_demo": True,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    repository_id = created.json()["id"]

    detail = client.get(
        f"/api/v1/code/repositories/{repository_id}", headers=headers
    ).json()
    assert detail["detected_manifests"] == []

    repo = db.get(Repository, uuid.UUID(repository_id))
    repo.detected_manifests = ["pyproject.toml", "requirements.txt"]
    db.commit()

    detail = client.get(
        f"/api/v1/code/repositories/{repository_id}", headers=headers
    ).json()
    assert detail["detected_manifests"] == ["pyproject.toml", "requirements.txt"]


def test_demo_scan_records_no_scanner_version(client, demo_accounts):
    """A fixture replay must never carry a version, as if a tool had run."""
    tokens = login(client, **demo_accounts["admin"])
    headers = auth_header(tokens["access_token"])
    created = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": "acme/version-honesty",
            "description": "Version honesty",
            "default_branch": "main",
            "language": "python",
            "is_demo": True,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    repository_id = created.json()["id"]

    trigger = client.post(
        f"/api/v1/code/repositories/{repository_id}/scans",
        json={"mode": "demo_fixture"},
        headers=headers,
    )
    assert trigger.status_code == 202, trigger.text
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass

    with SessionLocal() as session:
        executions = list(session.execute(select(ScanExecution)).scalars().all())
    assert executions
    assert all(execution.scanner_version is None for execution in executions)
