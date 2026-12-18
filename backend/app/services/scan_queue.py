"""Queue insertion shared by the API and the webhook handler."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.timeutils import utcnow
from app.db.models.code import Repository, ScanJob
from app.db.models.enums import ScanExecutionMode, ScanJobStatus, ScanTrigger
from app.repositories.code_intelligence import ScanJobRepository
from app.scanners.registry import registry
from app.services.audit_modules import normalize_modules, scanners_for_modules
from app.services.scan_execution import job_dedupe_key

# Repeat triggers inside this window (e.g. a webhook storm, a double click)
# collapse onto the same job.
_DEDUPE_BUCKET_SECONDS = 300

_ACTIVE_STATUSES = (ScanJobStatus.QUEUED, ScanJobStatus.RUNNING)


def scanners_for(repository: Repository, requested: list[str] | None = None) -> list[str]:
    if requested:
        unknown = sorted(set(requested) - registry.keys())
        if unknown:
            raise ValueError(f"Unknown scanners: {', '.join(unknown)}")
        return sorted(set(requested))
    if repository.scanners:
        return sorted(set(repository.scanners))
    return sorted(spec.key for spec in registry.for_language(repository.language))


def enqueue_scan(
    db: Session,
    repository: Repository,
    *,
    mode: str = ScanExecutionMode.SANDBOX,
    trigger: str = ScanTrigger.MANUAL,
    branch: str | None = None,
    commit_sha: str | None = None,
    scanners: list[str] | None = None,
    modules: list[str] | None = None,
    requested_by_id: uuid.UUID | None = None,
    allow_blocked: bool = True,
    now: datetime | None = None,
) -> tuple[ScanJob | None, bool]:
    """Create (or reuse) a queued scan job.

    Returns ``(job, deduplicated)``. ``None`` is returned only when the caller
    explicitly sets ``allow_blocked=False`` and the sandbox is unavailable;
    otherwise an unavailable sandbox produces a ``blocked`` job whose status is
    separate from any webhook acknowledgement.

    Deduplication collapses repeat triggers inside a five-minute bucket while
    the previous job is still queued or running. Once that job reaches a
    terminal state its dedupe slot is released, so a legitimate re-scan always
    succeeds instead of colliding with the unique constraint (finding F1).
    """
    timestamp = now or utcnow()
    target_branch = branch or repository.default_branch
    selected_modules = normalize_modules(modules)
    if mode == ScanExecutionMode.WEBSITE_HEALTH:
        selected = ["website_health"]
    elif selected_modules:
        base = scanners_for(repository, scanners)
        allowed = scanners_for_modules(selected_modules)
        if not allowed:
            raise ValueError(
                "The selected audit modules do not run repository scanners. Use the website "
                "audit instead."
            )
        selected = sorted(set(base) & allowed)
        if not selected:
            raise ValueError(
                "None of the repository's scanners apply to the selected audit modules."
            )
    else:
        selected = scanners_for(repository, scanners)
    key = job_dedupe_key(
        repository.id, target_branch, commit_sha, mode, selected, selected_modules
    )
    bucket = int(timestamp.timestamp()) // _DEDUPE_BUCKET_SECONDS
    dedupe_key = f"{key}:{bucket}"

    jobs = ScanJobRepository(db)
    existing = jobs.find_by_dedupe_key(repository.organization_id, dedupe_key)
    if existing is not None and existing.status in _ACTIVE_STATUSES:
        return existing, True
    if existing is not None:
        # A finished job owns the slot. Release it in its own statement so the
        # unique constraint only guards genuinely concurrent triggers.
        existing.dedupe_key = None
        db.flush()

    job = _build_job(
        db,
        repository,
        dedupe_key=dedupe_key,
        trigger=trigger,
        mode=mode,
        branch=target_branch,
        commit_sha=commit_sha,
        scanners=selected,
        modules=selected_modules,
        requested_by_id=requested_by_id,
        allow_blocked=allow_blocked,
        timestamp=timestamp,
    )
    if job is None:
        return None, False
    return _insert(db, jobs, repository, job, dedupe_key)


def _build_job(
    db: Session,
    repository: Repository,
    *,
    dedupe_key: str,
    trigger: str,
    mode: str,
    branch: str,
    commit_sha: str | None,
    scanners: list[str],
    requested_by_id: uuid.UUID | None,
    allow_blocked: bool,
    timestamp: datetime,
    modules: list[str] | None = None,
) -> ScanJob | None:
    del db  # kept for signature symmetry with future executors
    job = ScanJob(
        organization_id=repository.organization_id,
        repository_id=repository.id,
        status=ScanJobStatus.QUEUED,
        trigger=trigger,
        execution_mode=mode,
        branch=branch,
        commit_sha=commit_sha,
        requested_scanners=scanners,
        requested_by_id=requested_by_id,
        dedupe_key=dedupe_key,
        queued_at=timestamp,
        max_attempts=settings.code_scan_max_attempts,
    )
    if modules:
        job.summary = {"audit_modules": list(modules)}

    sandbox_missing = mode == ScanExecutionMode.SANDBOX and not settings.sandbox_available
    if sandbox_missing:
        if not allow_blocked:
            return None
        job.status = ScanJobStatus.BLOCKED
        job.blocked_reason = "sandbox_not_configured"
        job.error = (
            "No isolated sandbox runner is configured (SANDBOX_RUNNER_URL and "
            "SANDBOX_RUNNER_TOKEN). Repository tooling is not executed on the API host."
        )
        job.finished_at = timestamp
    return job


def _insert(
    db: Session,
    jobs: ScanJobRepository,
    repository: Repository,
    job: ScanJob,
    dedupe_key: str,
) -> tuple[ScanJob, bool]:
    """Insert the job, resolving a lost race against the unique constraint.

    The insert runs inside a SAVEPOINT so a constraint violation rolls back
    only the insert — the caller's pending work (e.g. a webhook record) is
    untouched. The winner of the race is then re-read: if it is an active job
    the trigger is deduplicated onto it; if it is itself a terminal job its
    slot is released and the insert is retried once.
    """
    try:
        with db.begin_nested():
            jobs.add(job)
        return job, False
    except IntegrityError:
        winner = jobs.find_by_dedupe_key(repository.organization_id, dedupe_key)
        if winner is not None and winner.status in _ACTIVE_STATUSES:
            return winner, True
        if winner is None:
            raise
        winner.dedupe_key = None
        db.flush()
        with db.begin_nested():
            jobs.add(job)
        return job, False
