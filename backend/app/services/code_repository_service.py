"""Repository and scan services."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.timeutils import utcnow
from app.db.models.code import (
    GithubInstallation,
    PullRequestRecord,
    Repository,
    RepositoryAuditEvent,
    ScanJob,
)
from app.db.models.enums import (
    PullRequestStatus,
    RepositoryStatus,
    ScanExecutionMode,
    ScanJobStatus,
    ScanTrigger,
)
from app.db.models.identity import User
from app.repositories.code_intelligence import (
    CodeInvestigationRepository,
    FindingRepository,
    PatchRepository,
    PullRequestRepository,
    RepositoryRepository,
    ScanExecutionRepository,
    ScanJobRepository,
)
from app.scanners.registry import registry
from app.schemas.code_intelligence import (
    ActorRef,
    CodeFindingSummaryPoint,
    CodeSummary,
    CodeTrendResponse,
    RepositoryCreate,
    RepositoryDetail,
    RepositorySummary,
    RepositoryUpdate,
    ScanBlockedCheck,
    ScanExecutionResponse,
    ScanJobDetail,
    ScanJobSummary,
    ScanRequest,
    ScanTriggerResponse,
)
from app.schemas.common import Page
from app.services.audit_service import record_audit
from app.services.code_capabilities import capabilities
from app.services.scan_queue import enqueue_scan
from app.services.website_audit import normalize_website_url


class CodeRepositoryService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repositories = RepositoryRepository(db)
        self.scans = ScanJobRepository(db)
        self.executions = ScanExecutionRepository(db)
        self.findings = FindingRepository(db)
        self.patches = PatchRepository(db)
        self.pull_requests = PullRequestRepository(db)
        self.investigations = CodeInvestigationRepository(db)

    # ------------------------------------------------------------- repositories
    def list_repositories(
        self,
        actor: User,
        *,
        query: str | None = None,
        status: str | None = None,
        language: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[RepositorySummary]:
        result = self.repositories.search(
            actor.organization_id,
            query=query,
            status=status,
            language=language,
            page=page,
            page_size=page_size,
        )
        ids = [repo.id for repo in result.items]
        counts = self.findings.counts_by_repository(actor.organization_id, ids)
        latest = self.scans.latest_for_repositories(actor.organization_id, ids)
        scans_7d = self.scans.scans_per_repository(actor.organization_id, utcnow() - timedelta(days=7))
        items = [
            self._summary(repo, counts.get(repo.id, (0, 0)), latest.get(repo.id), scans_7d.get(repo.id, 0))
            for repo in result.items
        ]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_repository(self, actor: User, repository_id: uuid.UUID) -> RepositoryDetail:
        repository = self._get_or_404(actor, repository_id)
        counts = self.findings.counts_by_repository(actor.organization_id, [repository.id])
        latest = self.scans.latest_for_repositories(actor.organization_id, [repository.id])
        scans_7d = self.scans.scans_per_repository(actor.organization_id, utcnow() - timedelta(days=7))
        summary = self._summary(
            repository,
            counts.get(repository.id, (0, 0)),
            latest.get(repository.id),
            scans_7d.get(repository.id, 0),
        )
        return RepositoryDetail(
            **summary.model_dump(),
            scanners=list(repository.scanners or []),
            scan_config=dict(repository.scan_config or {}),
            installation_id=repository.installation_id,
            github_linked=repository.installation_id is not None,
            website_authorized=bool(repository.website_authorized),
            website_scan_status=self._website_scan_status(
                actor.organization_id, repository.id
            ),
            findings_total=self.findings.count_for_repository(
                actor.organization_id, repository.id
            ),
            patches_awaiting_approval=self._pending_patches(
                actor.organization_id, repository.id
            ),
            capabilities=capabilities().model_dump(),
        )

    def create_repository(
        self, actor: User, payload: RepositoryCreate, request=None
    ) -> RepositoryDetail:
        full_name = payload.full_name.strip().lower()
        if self.repositories.get_by_full_name(actor.organization_id, full_name) is not None:
            raise ConflictError("A repository with this full name is already registered.")
        if payload.is_demo and not settings.code_demo_scans_enabled:
            raise UnprocessableError(
                "Demo repositories are disabled on this deployment (CODE_DEMO_SCANS_ENABLED=false)."
            )
        scanner_keys = self._validate_scanners(payload.scanners)
        website_url: str | None = None
        website_authorized = False
        if payload.website_url and payload.website_url.strip():
            website_url = normalize_website_url(
                payload.website_url, list(settings.website_scan_allowed_hosts or [])
            )
            if not payload.website_authorized:
                raise UnprocessableError(
                    "Confirm you are authorized to scan this website before registering it."
                )
            website_authorized = True
        elif payload.website_authorized:
            raise UnprocessableError(
                "Add a website URL before authorizing website scanning."
            )
        owner, _, name = full_name.partition("/")
        repository = Repository(
            organization_id=actor.organization_id,
            full_name=full_name,
            name=name,
            owner=owner,
            description=payload.description.strip(),
            default_branch=payload.default_branch.strip(),
            language=payload.language,
            is_private=payload.is_private,
            is_demo=payload.is_demo,
            scanners=scanner_keys,
            scan_config=payload.scan_config,
            status=RepositoryStatus.ACTIVE,
            scan_enabled=True,
            website_url=website_url,
            website_authorized=website_authorized,
            created_by_id=actor.id,
        )
        self.repositories.add(repository)
        self._record(
            actor,
            repository,
            action="repository.registered",
            entity_type="repository",
            entity_id=str(repository.id),
            description=f"Registered repository {full_name}",
            data={
                "is_demo": payload.is_demo,
                "language": payload.language,
                "has_website": website_url is not None,
            },
        )
        record_audit(
            self.db,
            action="code.repository_registered",
            entity_type="repository",
            entity_id=repository.id,
            description=f"Repository {full_name} registered",
            actor=actor,
            request=request,
            data={"is_demo": payload.is_demo},
        )
        self.db.commit()
        return self.get_repository(actor, repository.id)

    def update_repository(
        self,
        actor: User,
        repository_id: uuid.UUID,
        payload: RepositoryUpdate,
        request=None,
    ) -> RepositoryDetail:
        repository = self._get_or_404(actor, repository_id)
        updates = payload.model_dump(exclude_unset=True)
        changed: list[str] = []

        if "status" in updates and updates["status"] is not None:
            target = str(updates.pop("status"))
            if repository.status == RepositoryStatus.DISCONNECTED:
                raise ConflictError(
                    "This repository is disconnected. Reconnect the GitHub installation to reactivate it."
                )
            if target != repository.status:
                repository.status = target
                changed.append("status")

        if "scan_enabled" in updates and updates["scan_enabled"] is not None:
            if repository.status == RepositoryStatus.DISCONNECTED and updates["scan_enabled"]:
                raise ConflictError("Disconnected repositories cannot be scanned.")
            repository.scan_enabled = bool(updates.pop("scan_enabled"))
            changed.append("scan_enabled")

        if "scanners" in updates and updates["scanners"] is not None:
            repository.scanners = self._validate_scanners(list(updates.pop("scanners")))
            changed.append("scanners")

        if "scan_config" in updates and updates["scan_config"] is not None:
            repository.scan_config = updates.pop("scan_config")
            changed.append("scan_config")

        for field in ("description", "default_branch", "language"):
            if field in updates and updates[field] is not None:
                value = updates.pop(field)
                if value != getattr(repository, field):
                    setattr(repository, field, value)
                    changed.append(field)

        if "website_url" in updates:
            raw_url = updates.pop("website_url")
            if raw_url is None or not str(raw_url).strip():
                if repository.website_url is not None or repository.website_authorized:
                    repository.website_url = None
                    repository.website_authorized = False
                    changed.append("website_url")
            else:
                normalized_url = normalize_website_url(
                    str(raw_url), list(settings.website_scan_allowed_hosts or [])
                )
                if normalized_url != repository.website_url:
                    repository.website_url = normalized_url
                    # A new target needs fresh authorization, even if the old
                    # target was authorized before.
                    repository.website_authorized = False
                    changed.append("website_url")

        if "website_authorized" in updates:
            authorized = updates.pop("website_authorized")
            if authorized is not None:
                want = bool(authorized)
                if want and not repository.website_url:
                    raise UnprocessableError(
                        "Add a website URL before authorizing website scanning."
                    )
                if want != bool(repository.website_authorized):
                    repository.website_authorized = want
                    changed.append("website_authorized")

        if changed:
            self._record(
                actor,
                repository,
                action="repository.updated",
                entity_type="repository",
                entity_id=str(repository.id),
                description=f"Updated {', '.join(sorted(changed))}",
                data={"fields": sorted(changed)},
            )
            record_audit(
                self.db,
                action="code.repository_updated",
                entity_type="repository",
                entity_id=repository.id,
                description=f"Repository {repository.full_name} updated",
                actor=actor,
                request=request,
                data={"fields": sorted(changed)},
            )
        self.db.commit()
        return self.get_repository(actor, repository_id)

    def disconnect_repository(
        self, actor: User, repository_id: uuid.UUID, request=None
    ) -> RepositoryDetail:
        repository = self._get_or_404(actor, repository_id)
        repository.status = RepositoryStatus.DISCONNECTED
        repository.scan_enabled = False
        self._record(
            actor,
            repository,
            action="repository.disconnected",
            entity_type="repository",
            entity_id=str(repository.id),
            description=f"Disconnected {repository.full_name}",
        )
        record_audit(
            self.db,
            action="code.repository_disconnected",
            entity_type="repository",
            entity_id=repository.id,
            description=f"Repository {repository.full_name} disconnected",
            actor=actor,
            request=request,
        )
        self.db.commit()
        return self.get_repository(actor, repository_id)

    # ------------------------------------------------------------------- scans
    def trigger_scan(
        self, actor: User, repository_id: uuid.UUID, payload: ScanRequest, request=None
    ) -> ScanTriggerResponse:
        repository = self._get_or_404(actor, repository_id)
        if repository.status != RepositoryStatus.ACTIVE:
            raise ConflictError("Only active repositories can be scanned.")
        if not repository.scan_enabled:
            raise ConflictError("Scanning is disabled for this repository.")

        if payload.mode == ScanExecutionMode.DEMO_FIXTURE:
            if not settings.code_demo_scans_enabled:
                raise UnprocessableError("Demo scans are disabled on this deployment.")
            if not repository.is_demo:
                raise UnprocessableError(
                    "Demo fixtures can only be replayed for repositories explicitly registered as demo. "
                    "Register a demo repository or configure an isolated sandbox for real scans."
                )
        if payload.mode == ScanExecutionMode.WEBSITE_HEALTH:
            if not repository.website_url:
                raise UnprocessableError(
                    "Register an authorized website URL before requesting a website audit."
                )
            if not repository.website_authorized:
                raise UnprocessableError(
                    "Confirm you are authorized to scan this website before requesting a website audit."
                )

        try:
            job, deduplicated = enqueue_scan(
                self.db,
                repository,
                mode=payload.mode,
                trigger=ScanTrigger.MANUAL,
                branch=payload.branch,
                commit_sha=payload.commit_sha,
                scanners=payload.scanners,
                modules=payload.modules,
                requested_by_id=actor.id,
            )
        except ValueError as exc:
            raise UnprocessableError(str(exc)) from exc

        if not deduplicated:
            self._record(
                actor,
                repository,
                action="scan.queued" if job.status == ScanJobStatus.QUEUED else "scan.blocked",
                entity_type="scan_job",
                entity_id=str(job.id),
                description=(
                    f"Queued {payload.mode} scan on {job.branch}"
                    if job.status == ScanJobStatus.QUEUED
                    else f"Scan blocked: {job.blocked_reason}"
                ),
                data={
                    "mode": payload.mode,
                    "scanners": job.requested_scanners,
                    "audit_modules": payload.modules or [],
                },
            )
            record_audit(
                self.db,
                action="code.scan_requested",
                entity_type="scan_job",
                entity_id=job.id,
                description=f"Scan requested for {repository.full_name}",
                actor=actor,
                request=request,
                data={"mode": payload.mode, "status": str(job.status)},
            )
        self.db.commit()
        return ScanTriggerResponse(
            job=self._scan_summary(job, repository.full_name),
            deduplicated=deduplicated,
            capabilities=capabilities(),
        )

    def list_scans(
        self,
        actor: User,
        *,
        repository_id: uuid.UUID | None = None,
        status: list[str] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[ScanJobSummary]:
        if repository_id is not None:
            self._get_or_404(actor, repository_id)
        result = self.scans.search(
            actor.organization_id,
            repository_id=repository_id,
            status=status,
            page=page,
            page_size=page_size,
        )
        names = self.repositories.names_for(
            actor.organization_id, [job.repository_id for job in result.items]
        )
        items = [self._scan_summary(job, names.get(job.repository_id, "")) for job in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_scan(self, actor: User, job_id: uuid.UUID) -> ScanJobDetail:
        job = self.scans.get_for_org(actor.organization_id, job_id)
        if job is None:
            raise NotFoundError("Scan job not found.")
        repository = self.db.get(Repository, job.repository_id)
        requested_by = self.db.get(User, job.requested_by_id) if job.requested_by_id else None
        summary = job.summary or {}
        executions = list(self.executions.for_job(job.id))
        progress = self._scan_progress(job, executions)
        return ScanJobDetail(
            **self._scan_summary(job, repository.full_name if repository else "").model_dump(),
            requested_by=ActorRef.of(requested_by),
            executions=[
                ScanExecutionResponse.model_validate(execution) for execution in executions
            ],
            findings_created=int(summary.get("findings_created") or 0),
            findings_updated=int(summary.get("findings_updated") or 0),
            **progress,
        )

    def cancel_scan(self, actor: User, job_id: uuid.UUID, request=None) -> ScanJobDetail:
        job = self.scans.get_for_org(actor.organization_id, job_id)
        if job is None:
            raise NotFoundError("Scan job not found.")
        if job.status not in (ScanJobStatus.QUEUED, ScanJobStatus.RUNNING):
            raise ConflictError(f"A '{job.status}' scan cannot be cancelled.")
        job.status = ScanJobStatus.CANCELLED
        job.finished_at = utcnow()
        repository = self.db.get(Repository, job.repository_id)
        if repository is not None:
            self._record(
                actor,
                repository,
                action="scan.cancelled",
                entity_type="scan_job",
                entity_id=str(job.id),
                description="Scan cancelled",
            )
        record_audit(
            self.db,
            action="code.scan_cancelled",
            entity_type="scan_job",
            entity_id=job.id,
            description="Scan cancelled",
            actor=actor,
            request=request,
        )
        self.db.commit()
        return self.get_scan(actor, job_id)

    # ----------------------------------------------------------- dashboard
    def summary(self, actor: User) -> CodeSummary:
        organization_id = actor.organization_id
        # Aggregates instead of loading every repository row (finding F8).
        severity = self.findings.count_open_by_severity(organization_id)
        scans_by_status = self.scans.count_by_status(organization_id)
        installation_count = int(
            self.db.execute(
                select(func.count(GithubInstallation.id)).where(
                    GithubInstallation.organization_id == organization_id,
                    GithubInstallation.status == "active",
                )
            ).scalar_one()
        )

        return CodeSummary(
            repositories=self.repositories.count_for_org(organization_id),
            repositories_active=self.repositories.count_for_org(
                organization_id, RepositoryStatus.ACTIVE
            ),
            repositories_demo=self.repositories.count_for_org(organization_id, is_demo=True),
            repositories_by_language=self.repositories.language_counts(organization_id),
            scans_24h=self.scans.scans_since(organization_id, utcnow() - timedelta(hours=24)),
            scans_queued=scans_by_status.get("queued", 0) + scans_by_status.get("running", 0),
            scans_failed_24h=self._failed_scans_24h(organization_id),
            last_scan_at=self.scans.last_scan_at(organization_id),
            findings_open=self.findings.open_count(organization_id),
            findings_critical=severity.get("critical", 0),
            findings_high=severity.get("high", 0),
            findings_by_severity=self.findings.count_by_field(organization_id, "severity"),
            findings_by_status=self.findings.count_by_field(organization_id, "status"),
            findings_by_scanner=self.findings.count_by_field(organization_id, "scanner"),
            patches_pending_approval=self.patches.count_pending_approval(organization_id),
            patches_total=self._patch_total(organization_id),
            pull_requests_open=self.db.execute(
                select(func.count(PullRequestRecord.id)).where(
                    PullRequestRecord.organization_id == organization_id,
                    PullRequestRecord.status == PullRequestStatus.OPEN,
                )
            ).scalar_one(),
            installations=installation_count,
            capabilities=capabilities(),
        )

    def trend(self, actor: User, days: int = 14) -> CodeTrendResponse:
        days = min(max(days, 1), 90)
        today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        points: list[CodeFindingSummaryPoint] = []
        for offset in range(days - 1, -1, -1):
            start = today - timedelta(days=offset)
            end = start + timedelta(days=1)
            points.append(
                CodeFindingSummaryPoint(
                    day=start.date().isoformat(),
                    opened=self.findings.created_between(actor.organization_id, start, end),
                    fixed=self.findings.fixed_between(actor.organization_id, start, end),
                )
            )
        return CodeTrendResponse(window_days=days, points=points)

    # ----------------------------------------------------------------- helpers
    def _get_or_404(self, actor: User, repository_id: uuid.UUID) -> Repository:
        repository = self.repositories.get_for_org(actor.organization_id, repository_id)
        if repository is None:
            raise NotFoundError("Repository not found.")
        return repository

    def _summary(
        self,
        repository: Repository,
        counts: tuple[int, int],
        latest: ScanJob | None,
        scans_7d: int,
    ) -> RepositorySummary:
        summary = RepositorySummary.model_validate(repository)
        return summary.model_copy(
            update={
                "open_findings": counts[0],
                "critical_findings": counts[1],
                "scans_7d": scans_7d,
                "last_scan_status": str(latest.status) if latest else None,
            }
        )

    def _scan_summary(self, job: ScanJob, repository_full_name: str) -> ScanJobSummary:
        summary = ScanJobSummary.model_validate(job)
        return summary.model_copy(
            update={
                "repository_full_name": repository_full_name,
                "is_demo": job.execution_mode == ScanExecutionMode.DEMO_FIXTURE,
                "audit_modules": list((job.summary or {}).get("audit_modules") or []),
            }
        )

    def _scan_progress(self, job: ScanJob, executions: list) -> dict:
        requested = [str(item) for item in (job.requested_scanners or [])]
        total = len(requested)
        status = str(job.status)
        completed = sum(
            1 for execution in executions if str(execution.status) in ("succeeded", "failed", "skipped")
        )
        blocked_checks: list[ScanBlockedCheck] = []
        if status == ScanJobStatus.BLOCKED:
            reason = job.blocked_reason or "blocked"
            detail = job.error or reason
            blocked_checks = [
                ScanBlockedCheck(
                    scanner=scanner,
                    status="blocked",
                    reason=f"{reason}: {detail}"[:300],
                )
                for scanner in (requested or ["scan"])
            ]
            stage = f"Blocked: {reason}"
            checks_completed = 0
        elif status == ScanJobStatus.QUEUED:
            stage = "Queued — waiting for a scan worker to claim the job"
            checks_completed = 0
        elif status == ScanJobStatus.RUNNING:
            current = next(
                (
                    str(execution.scanner)
                    for execution in executions
                    if str(execution.status) in ("pending", "running")
                ),
                "",
            )
            denominator = total or len(executions)
            stage = f"Running — {completed}/{denominator} checks finished"
            if current:
                stage += f" (current: {current})"
            checks_completed = completed
        elif status == ScanJobStatus.SUCCEEDED:
            checks_completed = total or completed
            stage = f"Completed — {checks_completed} requested check(s) finished"
            for execution in executions:
                if str(execution.status) in ("failed", "skipped"):
                    blocked_checks.append(
                        ScanBlockedCheck(
                            scanner=str(execution.scanner),
                            status=str(execution.status),
                            reason=str(execution.error or execution.status)[:300],
                        )
                    )
        elif status == ScanJobStatus.FAILED:
            stage = f"Failed: {(job.error or 'scan failed')[:180]}"
            checks_completed = completed
        elif status == ScanJobStatus.CANCELLED:
            stage = "Cancelled before completion"
            checks_completed = completed
        else:
            stage = status
            checks_completed = completed
        return {
            "stage": stage,
            "checks_total": total,
            "checks_completed": checks_completed,
            "blocked_checks": blocked_checks,
        }

    def _website_scan_status(
        self, organization_id: uuid.UUID, repository_id: uuid.UUID
    ) -> str | None:
        row = self.db.execute(
            select(ScanJob.status)
            .where(
                ScanJob.organization_id == organization_id,
                ScanJob.repository_id == repository_id,
                ScanJob.execution_mode == ScanExecutionMode.WEBSITE_HEALTH,
            )
            .order_by(ScanJob.created_at.desc())
            .limit(1)
        ).first()
        return str(row[0]) if row is not None else None

    def _validate_scanners(self, scanners: list[str]) -> list[str]:
        if not scanners:
            return []
        unknown = sorted(set(scanners) - registry.keys())
        if unknown:
            raise UnprocessableError(
                "Unknown scanners requested.",
                details={"unknown": unknown, "available": sorted(registry.keys())},
            )
        return sorted(set(scanners))

    def _pending_patches(self, organization_id: uuid.UUID, repository_id: uuid.UUID) -> int:
        return self.patches.count_pending_for_repository(organization_id, repository_id)

    def _patch_total(self, organization_id: uuid.UUID) -> int:
        return self.patches.count_for_org(organization_id)

    def _failed_scans_24h(self, organization_id: uuid.UUID) -> int:
        return self.scans.count_status_since(
            organization_id, ScanJobStatus.FAILED, utcnow() - timedelta(hours=24)
        )

    def _record(
        self,
        actor: User,
        repository: Repository | None,
        *,
        action: str,
        entity_type: str,
        entity_id: str,
        description: str,
        data: dict | None = None,
    ) -> None:
        self.db.add(
            RepositoryAuditEvent(
                organization_id=actor.organization_id,
                repository_id=repository.id if repository else None,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id[:64],
                description=description[:500],
                actor_id=actor.id,
                actor_label=actor.email[:160],
                data=data or {},
            )
        )
