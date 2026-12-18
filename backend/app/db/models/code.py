"""Code Intelligence domain models.

Every table is organization-scoped and every query in the service layer filters
on ``organization_id``. Relationships are intentionally *not* declared as ORM
relationships: the services join explicitly, which keeps tenant filtering
visible in the query instead of hidden behind lazy loading.

The operational tables (incidents, services, logs, approvals) are untouched by
this module; Code Intelligence is a separate domain that shares identity,
audit and error handling only.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import (
    CodeInvestigationStatus,
    FindingKind,
    FindingStatus,
    PatchApprovalStatus,
    PatchStatus,
    PatchValidationStatus,
    PullRequestStatus,
    RepositoryAccessLevel,
    RepositoryStatus,
    ScanExecutionMode,
    ScanExecutionStatus,
    ScanJobStatus,
    ScanTrigger,
    WebhookStatus,
)


class GithubInstallState(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One-time-use nonce for the GitHub App installation callback.

    ``build_install_state`` signs a JWT that carries this row's ``jti``. The
    callback consumes the row exactly once: replayed, expired or cross-organization
    states are refused, so a captured state value cannot attach an installation
    later or elsewhere.
    """

    __tablename__ = "github_install_states"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    jti: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GithubInstallation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One GitHub App installation belonging to an organization.

    ``installation_id`` is GitHub's numeric identifier. ``status`` is
    ``active``, ``suspended`` or ``revoked``; nothing is ever deleted so the
    audit trail of a removed installation stays intact.
    """

    __tablename__ = "github_installations"
    __table_args__ = (
        UniqueConstraint("organization_id", "installation_id", name="uq_github_installation_org"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    installation_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    account_login: Mapped[str] = mapped_column(String(160), nullable=False)
    account_type: Mapped[str] = mapped_column(String(40), nullable=False, default="Organization")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    repository_selection: Mapped[str] = mapped_column(String(24), nullable=False, default="selected")
    permissions: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    events: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Repository(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint("organization_id", "full_name", name="uq_repository_org_full_name"),
        UniqueConstraint(
            "organization_id", "github_repo_id", name="uq_repository_org_github_id"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    installation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("github_installations.id", ondelete="SET NULL"), index=True
    )
    github_repo_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    owner: Mapped[str] = mapped_column(String(160), nullable=False)
    default_branch: Mapped[str] = mapped_column(String(160), nullable=False, default="main")
    language: Mapped[str] = mapped_column(String(40), nullable=False, default="unknown")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    html_url: Mapped[str | None] = mapped_column(String(500))
    clone_url: Mapped[str | None] = mapped_column(String(500))
    is_private: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=RepositoryStatus.ACTIVE, index=True
    )
    scan_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # ``scanners`` lists registry keys; ``config`` holds per-scanner settings.
    scanners: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    scan_config: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    # Manifest files observed by repository analysis (requirements.txt, ...).
    detected_manifests: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Deliberately not a foreign key: scan_jobs already points at repositories,
    # and a circular FK pair breaks table ordering on some databases.
    last_scan_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Optional website target for discovery/health audits. Stored only after
    # the registering administrator confirms authorization to test the site.
    website_url: Mapped[str | None] = mapped_column(String(2048))
    website_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_website_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class RepositoryAccess(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-repository grant. Organization-wide access is the default; a grant
    with ``level=read`` narrows nothing and exists so explicit sharing lists are
    possible without changing the org boundary."""

    __tablename__ = "repository_access"
    __table_args__ = (
        UniqueConstraint("repository_id", "user_id", name="uq_repository_access_user"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    level: Mapped[str] = mapped_column(
        String(16), nullable=False, default=RepositoryAccessLevel.READ
    )


class ScanJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Queued unit of scan work.

    The row is the queue. Claiming uses ``SELECT ... FOR UPDATE SKIP LOCKED`` on
    PostgreSQL and a guarded ``UPDATE ... WHERE status='queued'`` on SQLite, so
    two workers can never own the same job.
    """

    __tablename__ = "scan_jobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "dedupe_key", name="uq_scan_job_dedupe"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ScanJobStatus.QUEUED, index=True
    )
    trigger: Mapped[str] = mapped_column(String(24), nullable=False, default=ScanTrigger.MANUAL)
    execution_mode: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ScanExecutionMode.SANDBOX
    )
    branch: Mapped[str] = mapped_column(String(160), nullable=False)
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    requested_scanners: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    worker_id: Mapped[str | None] = mapped_column(String(120))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked_reason: Mapped[str | None] = mapped_column(String(120))
    error: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


class ScanExecution(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One scanner process inside a scan job."""

    __tablename__ = "scan_executions"
    __table_args__ = (UniqueConstraint("scan_job_id", "scanner", name="uq_scan_execution_scanner"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scan_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("scan_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scanner: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ScanExecutionStatus.PENDING
    )
    exit_code: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Reported by the runner for real executions; always NULL for demo fixtures
    # so a fixture can never be mistaken for a versioned real scan.
    scanner_version: Mapped[str | None] = mapped_column(String(60))
    raw_output: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class CodeArtifact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A file stored on disk for one scan job (scanner output, summaries).

    ``path`` is always relative to the configured artifact root and recorded
    with a SHA-256 so a tampered or relocated file is detectable. Downloads
    resolve the path inside the root; traversal outside it is refused.
    """

    __tablename__ = "code_artifacts"
    __table_args__ = (UniqueConstraint("organization_id", "path", name="uq_code_artifact_org_path"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL"), index=True
    )
    scan_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scan_jobs.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False, default="scanner_output")
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Finding(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Normalized issue, deduplicated by ``fingerprint`` within a repository."""

    __tablename__ = "findings"
    __table_args__ = (
        UniqueConstraint("repository_id", "fingerprint", name="uq_finding_repository_fingerprint"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(String(160), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(60), nullable=False, default="quality")
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="medium", index=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.8)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default=FindingKind.SCANNER)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=FindingStatus.OPEN, index=True
    )
    scanner: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    start_line: Mapped[int | None] = mapped_column(Integer)
    end_line: Mapped[int | None] = mapped_column(Integer)
    snippet: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    remediation_hint: Mapped[str] = mapped_column(Text, nullable=False, default="")
    branch: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    assigned_to_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class FindingOccurrence(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Append-only record of every scan that observed a finding."""

    __tablename__ = "finding_occurrences"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scan_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scan_jobs.id", ondelete="SET NULL"), index=True
    )
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    branch: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    start_line: Mapped[int | None] = mapped_column(Integer)
    snippet: Mapped[str] = mapped_column(Text, nullable=False, default="")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class FindingEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Append-only finding history (status changes, assignments, links)."""

    __tablename__ = "finding_events"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


class FindingComment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "finding_comments"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)


class CodeInvestigation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Evidence-backed analysis of one finding."""

    __tablename__ = "code_investigations"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=CodeInvestigationStatus.PENDING
    )
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="deterministic")
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    root_cause: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reasoning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    evidence: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    affected_component: Mapped[str] = mapped_column(Text, nullable=False, default="")
    business_impact: Mapped[str] = mapped_column(Text, nullable=False, default="")
    recommended_remediation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    validation_steps: Mapped[list | None] = mapped_column(JSONType)
    auto_remediation_safe: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_manual_investigation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class CodeAgentRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Audit record for each agent step in the code workflow."""

    __tablename__ = "code_agent_runs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("code_investigations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    input: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    output: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)


class PatchProposal(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "patch_proposals"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(28), nullable=False, default=PatchStatus.DRAFT, index=True
    )
    base_commit_sha: Mapped[str | None] = mapped_column(String(64))
    branch_name: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    diff: Mapped[str] = mapped_column(Text, nullable=False, default="")
    files_changed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    additions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deletions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    generated_by: Mapped[str] = mapped_column(String(24), nullable=False, default="human")
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # A patch is never "fixed"; it carries the last validation verdict verbatim.
    validation_status: Mapped[str | None] = mapped_column(String(24))
    validation_summary: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


class PatchFile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "patch_files"
    __table_args__ = (UniqueConstraint("patch_id", "path", name="uq_patch_file_path"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    patch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patch_proposals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    change_type: Mapped[str] = mapped_column(String(16), nullable=False, default="modified")
    additions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deletions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    diff: Mapped[str] = mapped_column(Text, nullable=False, default="")


class PatchValidation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "patch_validations"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    patch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patch_proposals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=PatchValidationStatus.QUEUED
    )
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="static_only")
    checks: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    tests_status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_run")
    tests_run: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tests_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sandbox_runner: Mapped[str | None] = mapped_column(String(120))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class PatchApproval(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "patch_approvals"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    patch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patch_proposals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=PatchApprovalStatus.PENDING
    )
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    acknowledged_tests_not_run: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PullRequestRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "pull_requests"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    patch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patch_proposals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=PullRequestStatus.BLOCKED, index=True
    )
    number: Mapped[int | None] = mapped_column(Integer)
    url: Mapped[str | None] = mapped_column(String(500))
    api_url: Mapped[str | None] = mapped_column(String(500))
    head_branch: Mapped[str] = mapped_column(String(200), nullable=False)
    base_branch: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    external_id: Mapped[str | None] = mapped_column(String(80))
    blocked_reason: Mapped[str | None] = mapped_column(String(120))
    error: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebhookEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Raw delivery record. Signature-verified before anything is parsed."""

    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("delivery_id", name="uq_webhook_delivery_id"),)

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL"), index=True
    )
    installation_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    delivery_id: Mapped[str] = mapped_column(String(80), nullable=False)
    event: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=WebhookStatus.RECEIVED, index=True
    )
    payload: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RepositoryAuditEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Domain-specific audit trail.

    Kept beside the global audit log so repository activity can be paginated
    and filtered without scanning the operational audit table.
    """

    __tablename__ = "repository_audit_events"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    entity_id: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    actor_label: Mapped[str] = mapped_column(String(160), nullable=False, default="system")
    data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
