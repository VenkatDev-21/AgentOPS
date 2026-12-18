"""Scan worker entry point.

Run one job:

    python -m app.worker.scan_worker --once

Run continuously:

    python -m app.worker.scan_worker --interval 2

The worker only executes ``demo_fixture`` jobs today. Sandbox jobs are marked
``blocked`` with an explicit reason until ``SANDBOX_RUNNER_URL`` points at a
provisioned isolated runner. No repository code is ever run in this process.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import UnprocessableError
from app.core.logging import configure_logging, get_logger
from app.core.timeutils import utcnow
from app.db.models.code import Repository, ScanExecution, ScanJob
from app.db.models.enums import ScanExecutionMode, ScanJobStatus
from app.db.session import session_scope
from app.repositories.code_intelligence import ScanJobRepository
from app.services.artifact_service import ArtifactStore
from app.services.code_audit import record_repo_event
from app.services.scan_execution import SandboxUnavailable, executor_for, mark_job_blocked

logger = get_logger(__name__)


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def _store_artifacts(db: Session, job: ScanJob) -> None:
    """Persist scan summary and raw scanner output when storage is configured.

    Artifact storage is auxiliary: a storage problem must never turn a
    successful scan into a failure, so problems are logged and swallowed.
    """
    if not settings.artifact_store_available:
        return
    store = ArtifactStore(db)
    try:
        store.store_text(
            organization_id=job.organization_id,
            repository_id=job.repository_id,
            scan_job_id=job.id,
            kind="scan_summary",
            name="summary.json",
            content=json.dumps(job.summary or {}, indent=2, sort_keys=True, default=str),
        )
        executions = (
            db.execute(select(ScanExecution).where(ScanExecution.scan_job_id == job.id))
            .scalars()
            .all()
        )
        for execution in executions:
            if execution.raw_output:
                store.store_text(
                    organization_id=job.organization_id,
                    repository_id=job.repository_id,
                    scan_job_id=job.id,
                    kind="scanner_output",
                    name=f"{execution.scanner}-raw-output.txt",
                    content=execution.raw_output,
                )
        store.purge_expired()
    except (UnprocessableError, OSError) as exc:
        logger.warning(
            "artifact_store_failed",
            extra={"ctx": {"job": str(job.id), "error": str(exc)[:200]}},
        )


def _audit(
    db: Session,
    job: ScanJob,
    action: str,
    description: str,
    *,
    worker_id: str,
    data: dict | None = None,
) -> None:
    """Org-scoped audit row for a worker-side lifecycle change (finding F7)."""
    record_repo_event(
        db,
        organization_id=job.organization_id,
        action=action,
        entity_type="scan_job",
        entity_id=str(job.id),
        description=description,
        repository_id=job.repository_id,
        actor_label=f"worker:{worker_id}",
        data=data or {},
    )


def execute_job(db: Session, job: ScanJob) -> ScanJob:
    repository = db.get(Repository, job.repository_id)
    if repository is None:
        job.status = ScanJobStatus.FAILED
        job.error = "Repository no longer exists."
        job.finished_at = utcnow()
        _audit(db, job, "scan.failed", "Scan failed: repository no longer exists", worker_id="unknown")
        db.commit()
        return job

    executor = executor_for(job.execution_mode)
    try:
        result = executor.execute(db, job, repository)
    except SandboxUnavailable as exc:
        mark_job_blocked(job, exc.reason, exc.detail)
        _audit(
            db,
            job,
            "scan.blocked",
            f"Scan blocked: {exc.reason}",
            worker_id="unknown",
            data={"reason": exc.reason, "detail": exc.detail[:300]},
        )
        db.commit()
        logger.warning(
            "scan_blocked",
            extra={"ctx": {"job": str(job.id), "reason": exc.reason}},
        )
        return job
    except Exception as exc:  # pragma: no cover - defensive
        job.status = ScanJobStatus.FAILED
        job.error = f"Scan failed: {exc}"[:4000]
        job.finished_at = utcnow()
        _audit(
            db,
            job,
            "scan.failed",
            f"Scan failed: {exc}"[:500],
            worker_id="unknown",
        )
        db.commit()
        logger.exception("scan_failed", extra={"ctx": {"job": str(job.id)}})
        return job

    now = utcnow()
    job.status = ScanJobStatus.SUCCEEDED
    job.progress = 100
    job.finished_at = now
    job.error = None
    job.blocked_reason = None
    prior_summary = job.summary or {}
    audit_modules = list(prior_summary.get("audit_modules") or [])
    job.summary = {
        "findings_created": result.findings_created,
        "findings_updated": result.findings_updated,
        "executions": [
            {
                "scanner": execution.scanner,
                "status": execution.status,
                "result_count": execution.result_count,
            }
            for execution in result.executions
        ],
        "is_demo": job.execution_mode == "demo_fixture",
        "notice": result.notice,
        "details": result.details,
        "audit_modules": audit_modules,
    }
    repository.last_scan_at = now
    repository.last_scan_job_id = job.id
    if job.execution_mode == ScanExecutionMode.WEBSITE_HEALTH:
        repository.last_website_scan_at = now
    _store_artifacts(db, job)
    _audit(
        db,
        job,
        "scan.succeeded",
        f"Scan succeeded with {result.findings_created} new findings",
        worker_id="unknown",
        data={
            "findings_created": result.findings_created,
            "findings_updated": result.findings_updated,
            "duplicates": result.findings_updated,
            "mode": job.execution_mode,
            "is_demo": job.execution_mode == "demo_fixture",
        },
    )
    db.commit()

    logger.info(
        "scan_completed",
        extra={
            "ctx": {
                "job": str(job.id),
                "created": result.findings_created,
                "updated": result.findings_updated,
            }
        },
    )
    return job


def run_once(db: Session, worker_id: str | None = None) -> ScanJob | None:
    jobs = ScanJobRepository(db)
    jobs.recover_expired()
    claimed_by = worker_id or default_worker_id()
    job = jobs.claim_next(claimed_by, settings.code_scan_lease_seconds)
    if job is None:
        return None
    _audit(
        db,
        job,
        "scan.started",
        f"Scan claimed by worker {claimed_by}",
        worker_id=claimed_by,
        data={"mode": job.execution_mode, "branch": job.branch},
    )
    return execute_job(db, job)


def run_forever(interval: float, worker_id: str) -> None:
    logger.info("scan_worker_started", extra={"ctx": {"worker": worker_id}})
    while True:
        try:
            with session_scope() as db:
                worked = run_once(db, worker_id)
            if worked is None:
                time.sleep(max(0.2, interval))
        except KeyboardInterrupt:  # pragma: no cover - operator action
            logger.info("scan_worker_stopped", extra={"ctx": {"worker": worker_id}})
            return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AgentOps code scan worker")
    parser.add_argument("--once", action="store_true", help="Claim and run a single job")
    parser.add_argument("--interval", type=float, default=None, help="Polling interval in seconds")
    parser.add_argument("--worker-id", default=None)
    args = parser.parse_args(argv)

    configure_logging()
    worker_id = args.worker_id or default_worker_id()

    if args.once:
        with session_scope() as db:
            job = run_once(db, worker_id)
        if job is None:
            print("No queued scan jobs.")  # noqa: T201 - CLI output
            return 0
        print(f"Scan job {job.id}: {job.status}")  # noqa: T201 - CLI output
        return 0

    run_forever(args.interval or settings.code_worker_poll_seconds, worker_id)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
