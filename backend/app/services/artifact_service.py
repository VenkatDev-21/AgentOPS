"""Org-scoped scan artifact storage (audit finding F5).

Artifact storage is opt-in via ``CODE_ARTIFACT_DIR``. Files live under
``{dir}/{organization_id}/{scan_job_id}/{name}``; every read resolves the
stored relative path and refuses anything that escapes the root, so path
traversal cannot reach other organizations or arbitrary files. Rows are
purged after ``code_artifact_retention_days`` by the scan worker.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFoundError, PermissionDeniedError, UnprocessableError
from app.core.timeutils import utcnow
from app.db.models.code import CodeArtifact, ScanJob
from app.db.models.identity import User

_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def safe_artifact_name(name: str) -> str:
    """Collapse a client-influenced name to a single safe path component.

    Separators are replaced, leading/trailing dots are stripped (so ``..`` can
    never survive as a relative-path component) and the result is length-capped.
    """
    cleaned = _UNSAFE_NAME.sub("_", name.strip()).strip(".")[:120]
    return cleaned or "artifact"


class ArtifactStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def root() -> Path:
        return Path(settings.code_artifact_dir).resolve()

    def store_text(
        self,
        *,
        organization_id: uuid.UUID,
        repository_id: uuid.UUID | None,
        scan_job_id: uuid.UUID | None,
        kind: str,
        name: str,
        content: str,
    ) -> CodeArtifact | None:
        """Persist one text artifact. Returns ``None`` when storage is off."""
        if not settings.artifact_store_available:
            return None
        payload = content.encode("utf-8")
        if len(payload) > settings.code_artifact_max_bytes:
            raise UnprocessableError(
                "Artifact exceeds the configured size limit.",
                details={"limit_bytes": settings.code_artifact_max_bytes, "size": len(payload)},
            )
        root = self.root()
        target = root / str(organization_id) / str(scan_job_id or "unassigned")
        target.mkdir(parents=True, exist_ok=True)
        resolved = (target / safe_artifact_name(name)).resolve()
        if root not in resolved.parents:
            # Defense in depth: never write outside the configured root.
            raise UnprocessableError("Artifact path escapes the storage root.")
        resolved.write_bytes(payload)

        artifact = CodeArtifact(
            organization_id=organization_id,
            repository_id=repository_id,
            scan_job_id=scan_job_id,
            kind=kind[:40],
            name=resolved.name,
            path=str(resolved.relative_to(root)),
            sha256=hashlib.sha256(payload).hexdigest(),
            size_bytes=len(payload),
        )
        self.db.add(artifact)
        self.db.flush()
        return artifact

    def list_for_job(self, actor: User, job_id: uuid.UUID) -> list[CodeArtifact]:
        job = self.db.get(ScanJob, job_id)
        if job is None or job.organization_id != actor.organization_id:
            raise NotFoundError("Scan job not found.")
        stmt = (
            select(CodeArtifact)
            .where(CodeArtifact.organization_id == actor.organization_id)
            .where(CodeArtifact.scan_job_id == job_id)
            .order_by(CodeArtifact.created_at)
        )
        return list(self.db.execute(stmt).scalars().all())

    def open_path(self, actor: User, artifact_id: uuid.UUID) -> tuple[CodeArtifact, Path]:
        """Resolve an artifact to a file path after tenant and traversal checks."""
        artifact = self.db.get(CodeArtifact, artifact_id)
        if artifact is None or artifact.organization_id != actor.organization_id:
            raise NotFoundError("Artifact not found.")
        if not settings.artifact_store_available:
            raise NotFoundError("Artifact storage is not configured on this deployment.")
        resolved = (self.root() / artifact.path).resolve()
        if self.root() not in resolved.parents:
            raise PermissionDeniedError("Artifact path escapes the storage root.")
        if not resolved.is_file():
            raise NotFoundError("Artifact file is missing from storage.")
        return artifact, resolved

    def purge_expired(self, *, now: datetime | None = None, retention_days: int | None = None) -> int:
        """Delete artifacts older than the retention window. Returns the count."""
        days = retention_days if retention_days is not None else settings.code_artifact_retention_days
        cutoff = (now or utcnow()) - timedelta(days=days)
        rows = (
            self.db.execute(select(CodeArtifact).where(CodeArtifact.created_at < cutoff))
            .scalars()
            .all()
        )
        root = self.root() if settings.artifact_store_available else None
        removed = 0
        for artifact in rows:
            if root is not None:
                resolved = (root / artifact.path).resolve()
                if root in resolved.parents and resolved.is_file():
                    resolved.unlink()
            self.db.delete(artifact)
            removed += 1
        if removed:
            # Make the deletions visible to later queries in this transaction.
            self.db.flush()
        return removed
