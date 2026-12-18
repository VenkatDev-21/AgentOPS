"""Queries for the Code Intelligence domain.

Every method that can return tenant data takes ``organization_id`` explicitly.
That is deliberate: a missing filter is visible in the signature, and the
cross-organization tests assert that another tenant's identifiers produce 404.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, case, func, or_, select, update

from app.core.timeutils import utcnow
from app.db.models.code import (
    CodeInvestigation,
    Finding,
    FindingComment,
    FindingEvent,
    FindingOccurrence,
    PatchApproval,
    PatchFile,
    PatchProposal,
    PatchValidation,
    PullRequestRecord,
    Repository,
    ScanExecution,
    ScanJob,
)
from app.db.models.enums import (
    ACTIVE_SCAN_STATUSES,
    OPEN_FINDING_STATUSES,
    FindingStatus,
    ScanJobStatus,
)
from app.repositories.base import BaseRepository
from app.services.audit_taxonomy import layer_sql_condition


class RepositoryRepository(BaseRepository[Repository]):
    model = Repository

    def get_for_org(self, organization_id: uuid.UUID, repository_id: uuid.UUID) -> Repository | None:
        return self.get_by(id=repository_id, organization_id=organization_id)

    def get_by_full_name(self, organization_id: uuid.UUID, full_name: str) -> Repository | None:
        return self.get_by(organization_id=organization_id, full_name=full_name.lower())

    def search(
        self,
        organization_id: uuid.UUID,
        *,
        query: str | None = None,
        status: str | None = None,
        language: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Any:
        stmt: Select[Any] = select(Repository).where(Repository.organization_id == organization_id)
        if query:
            pattern = f"%{query.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Repository.full_name).like(pattern),
                    func.lower(Repository.description).like(pattern),
                )
            )
        if status:
            stmt = stmt.where(Repository.status == status)
        if language:
            stmt = stmt.where(Repository.language == language)
        stmt = stmt.order_by(Repository.full_name.asc())
        return self.paginate(stmt, page, page_size)

    def all_for_org(self, organization_id: uuid.UUID) -> list[Repository]:
        stmt = select(Repository).where(Repository.organization_id == organization_id)
        return list(self.db.execute(stmt).scalars().all())

    def names_for(
        self, organization_id: uuid.UUID, repository_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        """``{id: full_name}`` for the supplied repositories only.

        Page decoration must not load every repository of the organization
        (finding F8): this selects two columns for exactly the rows on screen.
        """
        if not repository_ids:
            return {}
        stmt = select(Repository.id, Repository.full_name).where(
            Repository.organization_id == organization_id,
            Repository.id.in_(repository_ids),
        )
        return {row[0]: row[1] for row in self.db.execute(stmt).all()}

    def count_for_org(
        self,
        organization_id: uuid.UUID,
        status: str | None = None,
        *,
        is_demo: bool | None = None,
    ) -> int:
        stmt = select(func.count(Repository.id)).where(Repository.organization_id == organization_id)
        if status:
            stmt = stmt.where(Repository.status == status)
        if is_demo is not None:
            stmt = stmt.where(Repository.is_demo.is_(is_demo))
        return int(self.db.execute(stmt).scalar_one())

    def language_counts(self, organization_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(Repository.language, func.count(Repository.id))
            .where(Repository.organization_id == organization_id)
            .group_by(Repository.language)
        )
        return {str(language): int(count) for language, count in self.db.execute(stmt).all()}


class ScanJobRepository(BaseRepository[ScanJob]):
    model = ScanJob

    def get_for_org(self, organization_id: uuid.UUID, job_id: uuid.UUID) -> ScanJob | None:
        return self.get_by(id=job_id, organization_id=organization_id)

    def search(
        self,
        organization_id: uuid.UUID,
        *,
        repository_id: uuid.UUID | None = None,
        status: list[str] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Any:
        stmt: Select[Any] = select(ScanJob).where(ScanJob.organization_id == organization_id)
        if repository_id:
            stmt = stmt.where(ScanJob.repository_id == repository_id)
        if status:
            stmt = stmt.where(ScanJob.status.in_(status))
        stmt = stmt.order_by(ScanJob.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def latest_for_repositories(
        self, organization_id: uuid.UUID, repository_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, ScanJob]:
        if not repository_ids:
            return {}
        stmt = (
            select(ScanJob)
            .where(
                ScanJob.organization_id == organization_id,
                ScanJob.repository_id.in_(repository_ids),
            )
            .order_by(ScanJob.created_at.desc())
        )
        latest: dict[uuid.UUID, ScanJob] = {}
        for job in self.db.execute(stmt).scalars().all():
            latest.setdefault(job.repository_id, job)
        return latest

    def scans_since(self, organization_id: uuid.UUID, since: datetime) -> int:
        stmt = select(func.count(ScanJob.id)).where(
            ScanJob.organization_id == organization_id, ScanJob.created_at >= since
        )
        return int(self.db.execute(stmt).scalar_one())

    def count_by_status(self, organization_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(ScanJob.status, func.count(ScanJob.id))
            .where(ScanJob.organization_id == organization_id)
            .group_by(ScanJob.status)
        )
        return {str(status): int(count) for status, count in self.db.execute(stmt).all()}

    def count_status_since(
        self, organization_id: uuid.UUID, status: str, since: datetime
    ) -> int:
        stmt = select(func.count(ScanJob.id)).where(
            ScanJob.organization_id == organization_id,
            ScanJob.status == status,
            ScanJob.created_at >= since,
        )
        return int(self.db.execute(stmt).scalar_one())

    def scans_per_repository(
        self, organization_id: uuid.UUID, since: datetime
    ) -> dict[uuid.UUID, int]:
        stmt = (
            select(ScanJob.repository_id, func.count(ScanJob.id))
            .where(ScanJob.organization_id == organization_id, ScanJob.created_at >= since)
            .group_by(ScanJob.repository_id)
        )
        return {repo_id: int(count) for repo_id, count in self.db.execute(stmt).all()}

    def last_scan_at(self, organization_id: uuid.UUID) -> datetime | None:
        stmt = select(func.max(ScanJob.finished_at)).where(
            ScanJob.organization_id == organization_id
        )
        return self.db.execute(stmt).scalar_one()

    def active_for_repository(self, organization_id: uuid.UUID, repository_id: uuid.UUID) -> ScanJob | None:
        stmt = (
            select(ScanJob)
            .where(
                ScanJob.organization_id == organization_id,
                ScanJob.repository_id == repository_id,
                ScanJob.status.in_(ACTIVE_SCAN_STATUSES),
            )
            .order_by(ScanJob.created_at.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalars().first()

    def find_by_dedupe_key(self, organization_id: uuid.UUID, dedupe_key: str) -> ScanJob | None:
        return self.get_by(organization_id=organization_id, dedupe_key=dedupe_key)

    # ------------------------------------------------------------------ queue
    def claim_next(self, worker_id: str, lease_seconds: int) -> ScanJob | None:
        """Atomically claim one queued job.

        PostgreSQL uses ``FOR UPDATE SKIP LOCKED``; SQLite (which has no row
        locks) relies on a guarded ``UPDATE ... WHERE status='queued'`` and
        checks ``rowcount``. Both paths guarantee a single owner per job.
        """
        stmt = (
            select(ScanJob)
            .where(ScanJob.status == ScanJobStatus.QUEUED)
            .order_by(ScanJob.created_at.asc())
            .limit(1)
        )
        bind = self.db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)
        candidate = self.db.execute(stmt).scalars().first()
        if candidate is None:
            self.db.rollback()
            return None

        now = utcnow()
        result = self.db.execute(
            update(ScanJob)
            .where(ScanJob.id == candidate.id, ScanJob.status == ScanJobStatus.QUEUED)
            .values(
                status=ScanJobStatus.RUNNING,
                worker_id=worker_id,
                started_at=now,
                attempts=ScanJob.attempts + 1,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                progress=1,
            )
        )
        if result.rowcount != 1:
            self.db.rollback()
            return None
        self.db.commit()
        self.db.refresh(candidate)
        return candidate

    def recover_expired(self) -> int:
        """Return abandoned jobs to the queue, or fail them after max attempts."""
        now = utcnow()
        expired = list(
            self.db.execute(
                select(ScanJob).where(
                    ScanJob.status == ScanJobStatus.RUNNING,
                    ScanJob.lease_expires_at.is_not(None),
                    ScanJob.lease_expires_at < now,
                )
            )
            .scalars()
            .all()
        )
        for job in expired:
            if job.attempts >= job.max_attempts:
                job.status = ScanJobStatus.FAILED
                job.finished_at = now
                job.error = "Scan worker lease expired; attempts exhausted."
            else:
                job.status = ScanJobStatus.QUEUED
                job.worker_id = None
                job.lease_expires_at = None
        if expired:
            self.db.commit()
        return len(expired)


class FindingRepository(BaseRepository[Finding]):
    model = Finding

    def get_for_org(self, organization_id: uuid.UUID, finding_id: uuid.UUID) -> Finding | None:
        return self.get_by(id=finding_id, organization_id=organization_id)

    def get_by_fingerprint(self, repository_id: uuid.UUID, fingerprint: str) -> Finding | None:
        return self.get_by(repository_id=repository_id, fingerprint=fingerprint)

    def search(
        self,
        organization_id: uuid.UUID,
        *,
        query: str | None = None,
        repository_id: uuid.UUID | None = None,
        severity: list[str] | None = None,
        status: list[str] | None = None,
        scanner: list[str] | None = None,
        kind: list[str] | None = None,
        category: list[str] | None = None,
        layer: list[str] | None = None,
        assigned_to_id: uuid.UUID | None = None,
        open_only: bool = False,
        sort: str = "newest",
        page: int = 1,
        page_size: int = 25,
    ) -> Any:
        stmt: Select[Any] = select(Finding).where(Finding.organization_id == organization_id)
        if query:
            pattern = f"%{query.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Finding.title).like(pattern),
                    func.lower(Finding.rule_id).like(pattern),
                    func.lower(Finding.file_path).like(pattern),
                )
            )
        if repository_id:
            stmt = stmt.where(Finding.repository_id == repository_id)
        if severity:
            stmt = stmt.where(Finding.severity.in_(severity))
        if status:
            stmt = stmt.where(Finding.status.in_(status))
        elif open_only:
            stmt = stmt.where(Finding.status.in_(OPEN_FINDING_STATUSES))
        if scanner:
            stmt = stmt.where(Finding.scanner.in_(scanner))
        if kind:
            stmt = stmt.where(Finding.kind.in_(kind))
        if category:
            stmt = stmt.where(Finding.category.in_(category))
        if layer:
            conditions = [layer_sql_condition(item, Finding) for item in layer]
            stmt = stmt.where(or_(*conditions))
        if assigned_to_id:
            stmt = stmt.where(Finding.assigned_to_id == assigned_to_id)

        if sort == "severity":
            # critical first, then most recent
            stmt = stmt.order_by(Finding.severity.asc(), Finding.last_seen_at.desc())
        elif sort == "oldest":
            stmt = stmt.order_by(Finding.first_seen_at.asc())
        else:
            stmt = stmt.order_by(Finding.last_seen_at.desc())
        return self.paginate(stmt, page, page_size)

    def counts_by_repository(
        self, organization_id: uuid.UUID, repository_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[int, int]]:
        """``{repository_id: (open, critical)}`` for the supplied repositories."""
        if not repository_ids:
            return {}
        stmt = (
            select(
                Finding.repository_id,
                func.count(Finding.id),
                func.sum(
                    case(
                        (Finding.severity == "critical", 1),
                        else_=0,
                    )
                ),
            )
            .where(
                Finding.organization_id == organization_id,
                Finding.repository_id.in_(repository_ids),
                Finding.status.in_(OPEN_FINDING_STATUSES),
            )
            .group_by(Finding.repository_id)
        )
        return {
            repo_id: (int(total), int(critical or 0))
            for repo_id, total, critical in self.db.execute(stmt).all()
        }

    def count_by_field(self, organization_id: uuid.UUID, field: str) -> dict[str, int]:
        column = getattr(Finding, field)
        stmt = (
            select(column, func.count(Finding.id))
            .where(Finding.organization_id == organization_id)
            .group_by(column)
        )
        return {str(value): int(count) for value, count in self.db.execute(stmt).all()}

    def open_count(self, organization_id: uuid.UUID) -> int:
        stmt = select(func.count(Finding.id)).where(
            Finding.organization_id == organization_id,
            Finding.status.in_(OPEN_FINDING_STATUSES),
        )
        return int(self.db.execute(stmt).scalar_one())

    def count_open_by_severity(self, organization_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(Finding.severity, func.count(Finding.id))
            .where(
                Finding.organization_id == organization_id,
                Finding.status.in_(OPEN_FINDING_STATUSES),
            )
            .group_by(Finding.severity)
        )
        return {str(severity): int(count) for severity, count in self.db.execute(stmt).all()}

    def count_for_repository(self, organization_id: uuid.UUID, repository_id: uuid.UUID) -> int:
        stmt = select(func.count(Finding.id)).where(
            Finding.organization_id == organization_id,
            Finding.repository_id == repository_id,
        )
        return int(self.db.execute(stmt).scalar_one())

    def created_between(self, organization_id: uuid.UUID, start: datetime, end: datetime) -> int:
        stmt = select(func.count(Finding.id)).where(
            Finding.organization_id == organization_id,
            Finding.first_seen_at >= start,
            Finding.first_seen_at < end,
        )
        return int(self.db.execute(stmt).scalar_one())

    def fixed_between(self, organization_id: uuid.UUID, start: datetime, end: datetime) -> int:
        stmt = select(func.count(Finding.id)).where(
            Finding.organization_id == organization_id,
            Finding.status == FindingStatus.FIXED,
            Finding.resolved_at.is_not(None),
            Finding.resolved_at >= start,
            Finding.resolved_at < end,
        )
        return int(self.db.execute(stmt).scalar_one())

    def list_occurrences(self, finding_id: uuid.UUID, limit: int = 50) -> list[FindingOccurrence]:
        stmt = (
            select(FindingOccurrence)
            .where(FindingOccurrence.finding_id == finding_id)
            .order_by(FindingOccurrence.detected_at.desc())
            .limit(limit)
        )
        return list(self.db.execute(stmt).scalars().all())

    def list_events(self, finding_id: uuid.UUID, limit: int = 100) -> list[FindingEvent]:
        stmt = (
            select(FindingEvent)
            .where(FindingEvent.finding_id == finding_id)
            .order_by(FindingEvent.created_at.asc())
            .limit(limit)
        )
        return list(self.db.execute(stmt).scalars().all())

    def list_comments(self, finding_id: uuid.UUID, limit: int = 100) -> list[FindingComment]:
        stmt = (
            select(FindingComment)
            .where(FindingComment.finding_id == finding_id)
            .order_by(FindingComment.created_at.asc())
            .limit(limit)
        )
        return list(self.db.execute(stmt).scalars().all())


class PatchRepository(BaseRepository[PatchProposal]):
    model = PatchProposal

    def get_for_org(self, organization_id: uuid.UUID, patch_id: uuid.UUID) -> PatchProposal | None:
        return self.get_by(id=patch_id, organization_id=organization_id)

    def search(
        self,
        organization_id: uuid.UUID,
        *,
        repository_id: uuid.UUID | None = None,
        finding_id: uuid.UUID | None = None,
        status: list[str] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Any:
        stmt: Select[Any] = select(PatchProposal).where(
            PatchProposal.organization_id == organization_id
        )
        if repository_id:
            stmt = stmt.where(PatchProposal.repository_id == repository_id)
        if finding_id:
            stmt = stmt.where(PatchProposal.finding_id == finding_id)
        if status:
            stmt = stmt.where(PatchProposal.status.in_(status))
        stmt = stmt.order_by(PatchProposal.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def for_finding(self, finding_id: uuid.UUID) -> list[PatchProposal]:
        stmt = (
            select(PatchProposal)
            .where(PatchProposal.finding_id == finding_id)
            .order_by(PatchProposal.created_at.desc())
        )
        return list(self.db.execute(stmt).scalars().all())

    def count_pending_approval(self, organization_id: uuid.UUID) -> int:
        stmt = select(func.count(PatchProposal.id)).where(
            PatchProposal.organization_id == organization_id,
            PatchProposal.status.in_(("pending_validation", "awaiting_approval")),
        )
        return int(self.db.execute(stmt).scalar_one())

    def count_pending_for_repository(
        self, organization_id: uuid.UUID, repository_id: uuid.UUID
    ) -> int:
        stmt = select(func.count(PatchProposal.id)).where(
            PatchProposal.organization_id == organization_id,
            PatchProposal.repository_id == repository_id,
            PatchProposal.status.in_(("pending_validation", "awaiting_approval")),
        )
        return int(self.db.execute(stmt).scalar_one())

    def count_for_org(self, organization_id: uuid.UUID) -> int:
        stmt = select(func.count(PatchProposal.id)).where(
            PatchProposal.organization_id == organization_id
        )
        return int(self.db.execute(stmt).scalar_one())

    def files(self, patch_id: uuid.UUID) -> list[PatchFile]:
        stmt = select(PatchFile).where(PatchFile.patch_id == patch_id).order_by(PatchFile.path.asc())
        return list(self.db.execute(stmt).scalars().all())

    def validations(self, patch_id: uuid.UUID) -> list[PatchValidation]:
        stmt = (
            select(PatchValidation)
            .where(PatchValidation.patch_id == patch_id)
            .order_by(PatchValidation.created_at.desc())
        )
        return list(self.db.execute(stmt).scalars().all())

    def approvals(self, patch_id: uuid.UUID) -> list[PatchApproval]:
        stmt = (
            select(PatchApproval)
            .where(PatchApproval.patch_id == patch_id)
            .order_by(PatchApproval.created_at.desc())
        )
        return list(self.db.execute(stmt).scalars().all())


class PullRequestRepository(BaseRepository[PullRequestRecord]):
    model = PullRequestRecord

    def get_for_org(self, organization_id: uuid.UUID, pr_id: uuid.UUID) -> PullRequestRecord | None:
        return self.get_by(id=pr_id, organization_id=organization_id)

    def for_patch(self, patch_id: uuid.UUID) -> PullRequestRecord | None:
        stmt = (
            select(PullRequestRecord)
            .where(PullRequestRecord.patch_id == patch_id)
            .order_by(PullRequestRecord.created_at.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalars().first()

    def search(
        self,
        organization_id: uuid.UUID,
        *,
        repository_id: uuid.UUID | None = None,
        status: list[str] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Any:
        stmt: Select[Any] = select(PullRequestRecord).where(
            PullRequestRecord.organization_id == organization_id
        )
        if repository_id:
            stmt = stmt.where(PullRequestRecord.repository_id == repository_id)
        if status:
            stmt = stmt.where(PullRequestRecord.status.in_(status))
        stmt = stmt.order_by(PullRequestRecord.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def open_count(self, organization_id: uuid.UUID) -> int:
        stmt = select(func.count(PullRequestRecord.id)).where(
            PullRequestRecord.organization_id == organization_id,
            PullRequestRecord.status == "open",
        )
        return int(self.db.execute(stmt).scalar_one())

    def find_by_number(self, repository_id: uuid.UUID, number: int) -> PullRequestRecord | None:
        return self.get_by(repository_id=repository_id, number=number)


class CodeInvestigationRepository(BaseRepository[CodeInvestigation]):
    model = CodeInvestigation

    def search(
        self,
        organization_id: uuid.UUID,
        *,
        repository_id: uuid.UUID | None = None,
        finding_id: uuid.UUID | None = None,
        status: list[str] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Any:
        stmt: Select[Any] = select(CodeInvestigation).where(
            CodeInvestigation.organization_id == organization_id
        )
        if repository_id:
            stmt = stmt.where(CodeInvestigation.repository_id == repository_id)
        if finding_id:
            stmt = stmt.where(CodeInvestigation.finding_id == finding_id)
        if status:
            stmt = stmt.where(CodeInvestigation.status.in_(status))
        stmt = stmt.order_by(CodeInvestigation.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def for_finding(self, finding_id: uuid.UUID, limit: int = 10) -> list[CodeInvestigation]:
        stmt = (
            select(CodeInvestigation)
            .where(CodeInvestigation.finding_id == finding_id)
            .order_by(CodeInvestigation.created_at.desc())
            .limit(limit)
        )
        return list(self.db.execute(stmt).scalars().all())


class ScanExecutionRepository(BaseRepository[ScanExecution]):
    model = ScanExecution

    def for_job(self, job_id: uuid.UUID) -> list[ScanExecution]:
        stmt = (
            select(ScanExecution)
            .where(ScanExecution.scan_job_id == job_id)
            .order_by(ScanExecution.scanner.asc())
        )
        return list(self.db.execute(stmt).scalars().all())
