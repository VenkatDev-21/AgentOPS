"""Artifact storage wiring between the image, Compose and the app default.

The worker runs as a non-root user and ``ArtifactStore`` silently degrades
when it cannot write (storage is auxiliary, so a scan still succeeds). That
made a real bug invisible: ``code-artifacts`` was mounted over a directory the
image never created, so Docker owned the volume root as ``root:root`` and the
worker could not write a single artifact.

These tests pin the three things that must stay in agreement:
1. the volume is mounted at the path the app writes to (``/app`` +
   ``CODE_ARTIFACT_DIR``),
2. ``CODE_ARTIFACT_DIR``'s default is the relative form of that path,
3. the directory exists in the image with the runtime user's ownership.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
COMPOSE_FILE = BACKEND_DIR.parent / "docker-compose.yml"
DOCKERFILE = BACKEND_DIR / "Dockerfile"

MOUNT_TARGET = "/app/storage/code-intelligence"


def _compose_text() -> str:
    if not COMPOSE_FILE.is_file():
        pytest.skip(f"{COMPOSE_FILE} is not present")
    return COMPOSE_FILE.read_text(encoding="utf-8")


def test_both_services_mount_the_artifact_volume() -> None:
    """The worker writes artifacts and the API serves them; both need the volume."""
    compose = _compose_text()

    mounts = re.findall(r"code-artifacts:([^\s]+)", compose)
    assert mounts, "docker-compose.yml mounts the code-artifacts volume nowhere"
    assert set(mounts) == {MOUNT_TARGET}, mounts


def test_artifact_dir_default_matches_the_mount_target() -> None:
    """``CODE_ARTIFACT_DIR`` is relative to WORKDIR /app; it must point at the mount."""
    compose = _compose_text()

    default = re.search(r"CODE_ARTIFACT_DIR:\s*\$\{CODE_ARTIFACT_DIR:-([^}]+)\}", compose)
    assert default is not None, "CODE_ARTIFACT_DIR has no compose default"
    assert f"/app/{default.group(1).strip()}" == MOUNT_TARGET, default.group(1)


def test_image_creates_the_artifact_dir_for_the_runtime_user() -> None:
    """A missing directory becomes a root-owned volume root the worker cannot write."""
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")

    mkdir_line = next(
        (line for line in dockerfile.splitlines() if "mkdir -p" in line),
        "",
    )
    assert "storage/code-intelligence" in mkdir_line, mkdir_line
    # /app (and therefore the new directory) is handed to the runtime user.
    assert "chown -R app:app /app" in dockerfile
    assert dockerfile.index("mkdir -p") < dockerfile.index("USER app")
