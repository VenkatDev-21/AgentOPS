"""Scan execution adapters.

Two adapters exist:

* ``DemoFixtureExecutor`` replays a recorded payload and is explicitly
  synthetic. It never touches repository code.
* ``SandboxExecutor`` is the only path allowed to execute repository tooling.
  It dispatches to an isolated remote runner over HTTP (the contract is
  documented in ``docs/SANDBOX_SECURITY.md``); it never shells out locally and
  every failure mode fails closed: the job is recorded ``blocked`` with an
  explicit reason and produces no findings.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.timeutils import utcnow
from app.db.models.code import Repository, ScanExecution, ScanJob
from app.db.models.enums import ScanExecutionMode, ScanExecutionStatus
from app.scanners.demo_fixtures import DEMO_NOTICE, bundles_for
from app.scanners.detect import detect_from_paths
from app.scanners.ingest import ingest_findings
from app.scanners.normalizers import (
    UNSUPPORTED_OUTPUTS,
    NormalizedFinding,
    normalizer_for,
)
from app.scanners.registry import ScannerSpec, registry

if TYPE_CHECKING:
    from app.services.website_audit import WebsiteAuditExecutor


class SandboxUnavailable(RuntimeError):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


@dataclass(slots=True)
class ExecutionResult:
    scanner: str
    status: str
    result_count: int
    duration_ms: int = 0
    error: str | None = None


@dataclass(slots=True)
class ScanRunResult:
    executions: list[ExecutionResult] = field(default_factory=list)
    normalized: list[NormalizedFinding] = field(default_factory=list)
    findings_created: int = 0
    findings_updated: int = 0
    notice: str = ""
    details: dict = field(default_factory=dict)


class DemoFixtureExecutor:
    """Replay the recorded payload for the repository's language."""

    mode = ScanExecutionMode.DEMO_FIXTURE

    def execute(
        self, db: Session, job: ScanJob, repository: Repository, *, now: datetime | None = None
    ) -> ScanRunResult:
        timestamp = now or utcnow()
        bundles = bundles_for(repository.language)
        allowed = set(job.requested_scanners or [])
        result = ScanRunResult(notice=DEMO_NOTICE)

        for bundle in bundles:
            if allowed and bundle.scanner not in allowed:
                continue
            normalizer = normalizer_for(bundle.normalizer)
            normalized = normalizer(bundle.payload) if normalizer else []
            result.normalized.extend(normalized)
            result.executions.append(
                ExecutionResult(
                    scanner=bundle.scanner,
                    status=ScanExecutionStatus.SUCCEEDED,
                    result_count=len(normalized),
                )
            )

        if not result.executions:
            # Nothing matched the requested scanner set. Record that plainly
            # instead of pretending the scan ran.
            result.executions.append(
                ExecutionResult(
                    scanner="demo-fixture",
                    status=ScanExecutionStatus.SKIPPED,
                    result_count=0,
                    error="No demo bundle matches the requested scanners for this language.",
                )
            )

        created, updated = ingest_findings(
            db,
            organization_id=job.organization_id,
            repository=repository,
            job=job,
            normalized=result.normalized,
            now=timestamp,
        )
        result.findings_created = created
        result.findings_updated = updated

        for execution in result.executions:
            db.add(
                ScanExecution(
                    organization_id=job.organization_id,
                    scan_job_id=job.id,
                    scanner=execution.scanner,
                    status=execution.status,
                    exit_code=0 if execution.status == ScanExecutionStatus.SUCCEEDED else None,
                    duration_ms=execution.duration_ms,
                    result_count=execution.result_count,
                    raw_output=DEMO_NOTICE,
                    error=execution.error,
                )
            )
        return result


class SandboxExecutor:
    """Dispatch a scan to the isolated remote runner over HTTP.

    The contract (``POST /v1/scan``) is documented in docs/SANDBOX_SECURITY.md:
    the runner owns container creation, resource limits, network policy and
    workspace cleanup, authenticates callers via a bearer token and returns one
    record per scanner with exit code, duration, observed tool version, raw
    output and the workspace file listing it saw. This process only parses and
    ingests; it never executes repository code. Every pre-flight or transport
    failure raises :class:`SandboxUnavailable`, which the worker turns into a
    blocked job — findings are never produced from a failed dispatch.
    """

    mode = ScanExecutionMode.SANDBOX

    def __init__(
        self,
        runner_url: str | None = None,
        runner_token: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.runner_url = (runner_url or "").rstrip("/")
        self.runner_token = runner_token
        self._transport = transport

    def execute(
        self, db: Session, job: ScanJob, repository: Repository, *, now: datetime | None = None
    ) -> ScanRunResult:
        del now  # the runner reports its own durations
        if not settings.sandbox_execution_enabled:
            raise SandboxUnavailable(
                "sandbox_disabled",
                "SANDBOX_EXECUTION_ENABLED is false. Repository code is never executed on the API host.",
            )
        if not self.runner_url:
            raise SandboxUnavailable(
                "sandbox_not_configured",
                "No sandbox runner URL is configured (SANDBOX_RUNNER_URL).",
            )
        if not self.runner_token:
            raise SandboxUnavailable(
                "runner_token_missing",
                "SANDBOX_RUNNER_TOKEN is not set; the runner must authenticate its callers.",
            )
        if not repository.clone_url:
            raise SandboxUnavailable(
                "repository_not_clonable",
                "This repository has no clone URL; only GitHub-linked repositories "
                "can be scanned in the sandbox.",
            )

        scanners = self._scanner_plan(job, repository)
        if not scanners:
            raise SandboxUnavailable(
                "no_scanners_for_language",
                f"No registered scanner covers the language '{repository.language}'.",
            )

        response = self._dispatch(job, repository, scanners)
        try:
            body = response.json()
            runs = body["runs"]
            if not isinstance(runs, list):
                raise TypeError("runs must be a list")
        except (ValueError, KeyError, TypeError) as exc:
            raise SandboxUnavailable(
                "runner_response_invalid",
                "The sandbox runner response is not a valid scan result.",
            ) from exc
        return self._ingest(db, job, repository, runs)

    # -------------------------------------------------------------- transport
    def _dispatch(
        self, job: ScanJob, repository: Repository, scanners: list[dict[str, Any]]
    ) -> httpx.Response:
        payload = {
            "job_id": str(job.id),
            "repository": {
                "clone_url": repository.clone_url,
                "full_name": repository.full_name,
                "branch": job.branch or repository.default_branch,
                "commit": job.commit_sha,
            },
            "scanners": scanners,
            "limits": {
                "timeout_seconds": settings.sandbox_timeout_seconds,
                "memory_mb": settings.sandbox_memory_mb,
                "cpu": settings.sandbox_cpu_limit,
                "network_disabled": settings.sandbox_network_disabled,
            },
            "image": settings.sandbox_image,
        }
        try:
            with httpx.Client(
                base_url=self.runner_url,
                timeout=float(settings.sandbox_timeout_seconds),
                transport=self._transport,
            ) as client:
                response = client.post(
                    "/v1/scan",
                    json=payload,
                    headers={"Authorization": f"Bearer {self.runner_token}"},
                )
        except httpx.HTTPError as exc:
            raise SandboxUnavailable(
                "runner_unreachable",
                f"The sandbox runner could not be reached: {exc}",
            ) from exc

        if not response.is_success:
            # A non-2xx reply is a runner failure, not a malformed payload: the
            # body is diagnostic text, so classify it before attempting to read
            # scan results out of it.
            detail = response.text[:300] if response.text else "no response body"
            raise SandboxUnavailable(
                "runner_error",
                f"The sandbox runner returned HTTP {response.status_code}: {detail}",
            )
        return response

    def _scanner_plan(self, job: ScanJob, repository: Repository) -> list[dict[str, Any]]:
        requested = set(job.requested_scanners or [])
        plan: list[dict[str, Any]] = []
        for spec in registry.all():
            if repository.language not in spec.languages:
                continue
            if requested and spec.key not in requested:
                continue
            plan.append(
                {
                    "key": spec.key,
                    "command": list(spec.command),
                    "produces": spec.produces,
                    "version_command": list(spec.version_command),
                }
            )
        return plan

    # --------------------------------------------------------------- ingestion
    def _ingest(
        self, db: Session, job: ScanJob, repository: Repository, runs: list[Any]
    ) -> ScanRunResult:
        result = ScanRunResult()
        workspace_paths: list[str] = []

        for run in runs:
            if not isinstance(run, dict):
                continue
            scanner = str(run.get("scanner") or "unknown")
            succeeded = str(run.get("status") or "failed") == "succeeded"
            raw_output = run.get("output")
            output_text = raw_output if isinstance(raw_output, str) else None
            exit_code = run.get("exit_code")
            execution = ExecutionResult(
                scanner=scanner,
                status=ScanExecutionStatus.SUCCEEDED if succeeded else ScanExecutionStatus.FAILED,
                result_count=0,
                duration_ms=int(run.get("duration_ms") or 0),
                error=str(run.get("error"))[:500] if run.get("error") else None,
            )
            if succeeded and output_text:
                normalizer = self._normalizer(registry.get(scanner))
                if normalizer is None:
                    reason = UNSUPPORTED_OUTPUTS.get(scanner) or (
                        "no normalizer is registered for this output format"
                    )
                    execution.error = f"Scanner ran, but its findings are not ingested: {reason}."
                else:
                    try:
                        normalized = normalizer(json.loads(output_text))
                    except (ValueError, TypeError) as exc:
                        execution.status = ScanExecutionStatus.FAILED
                        execution.error = f"Scanner output could not be parsed ({exc})."[:500]
                    else:
                        result.normalized.extend(normalized)
                        execution.result_count = len(normalized)

            result.executions.append(execution)
            db.add(
                ScanExecution(
                    organization_id=job.organization_id,
                    scan_job_id=job.id,
                    scanner=scanner,
                    status=execution.status,
                    exit_code=exit_code if isinstance(exit_code, int) else None,
                    duration_ms=execution.duration_ms,
                    result_count=execution.result_count,
                    scanner_version=(
                        str(run.get("scanner_version"))[:60] if run.get("scanner_version") else None
                    ),
                    raw_output=output_text,
                    error=execution.error,
                )
            )
            paths = run.get("workspace_paths")
            if isinstance(paths, list):
                workspace_paths.extend(str(path) for path in paths)

        created, updated = ingest_findings(
            db,
            organization_id=job.organization_id,
            repository=repository,
            job=job,
            normalized=result.normalized,
            now=utcnow(),
        )
        result.findings_created = created
        result.findings_updated = updated

        if workspace_paths:
            # The runner saw the real workspace: record what it contained so
            # the UI can show evidence instead of assumptions.
            repository.detected_manifests = list(detect_from_paths(workspace_paths).manifests)
            db.flush()
        return result

    @staticmethod
    def _normalizer(spec: ScannerSpec | None):
        if spec is None:
            return None
        direct = normalizer_for(spec.key)
        if direct is not None:
            return direct
        if spec.produces == "sarif":
            # SARIF readers accept any tool that emits SARIF.
            return normalizer_for("sarif")
        return None


def executor_for(
    mode: str,
) -> DemoFixtureExecutor | SandboxExecutor | WebsiteAuditExecutor:
    if mode == ScanExecutionMode.DEMO_FIXTURE:
        return DemoFixtureExecutor()
    if mode == ScanExecutionMode.WEBSITE_HEALTH:
        # Imported lazily: the website audit module imports this module for its
        # result types, so a module-level import would be circular.
        from app.services.website_audit import WebsiteAuditExecutor

        return WebsiteAuditExecutor()
    return SandboxExecutor(settings.sandbox_runner_url, settings.sandbox_runner_token)


def mark_job_blocked(
    job: ScanJob, reason: str, detail: str, *, now: datetime | None = None
) -> None:
    job.status = "blocked"
    job.blocked_reason = reason[:120]
    job.error = detail[:4000]
    job.finished_at = now or utcnow()
    job.progress = 0


def job_dedupe_key(
    repository_id: uuid.UUID,
    branch: str,
    commit_sha: str | None,
    mode: str,
    scanners: list[str],
    modules: list[str] | None = None,
) -> str:
    tail = commit_sha or "head"
    scanner_part = ",".join(sorted(scanners)) or "default"
    key = f"{repository_id}:{branch}:{tail}:{mode}:{scanner_part}"
    if modules:
        key += ":m=" + ",".join(sorted(modules))
    return key[:200]
