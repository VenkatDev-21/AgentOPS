"""Request/response schemas for the Code Intelligence domain."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.redaction import redact, redact_mapping
from app.db.models.enums import RiskLevel, Severity


def _redact_text(value: str | None) -> str | None:
    """Display-layer defense (audit finding F6): mask secrets on the way out.

    Rows written before ingest-time redaction may still hold raw values; the
    ``[REDACTED:*]`` markers themselves never re-match, so this is idempotent.
    """
    if not value:
        return value
    return redact(value).text


def _redact_evidence(value: dict) -> dict:
    if not value:
        return value
    redacted, _counts = redact_mapping(value)
    return redacted


class ActorRef(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str

    @classmethod
    def of(cls, user) -> ActorRef | None:
        if user is None:
            return None
        return cls(id=user.id, full_name=user.full_name, email=user.email)


# --------------------------------------------------------------------- GitHub
class GithubStatus(BaseModel):
    configured: bool
    missing_settings: list[str]
    app_slug: str | None
    install_url: str | None
    webhook_path: str
    installations: int
    repositories: int
    docs: str
    note: str


class GithubInstallationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    installation_id: int
    account_login: str
    account_type: str
    status: str
    repository_selection: str
    permissions: dict
    suspended_at: datetime | None
    last_synced_at: datetime | None
    created_at: datetime


class GithubInstallRequest(BaseModel):
    installation_id: int = Field(gt=0)
    setup_action: Literal["install", "update"] = "install"


class GithubRepoSelection(BaseModel):
    github_repo_id: int
    full_name: str
    default_branch: str = "main"
    private: bool = True
    language: str | None = None
    html_url: str | None = None
    clone_url: str | None = None
    description: str = ""
    archived: bool = False


class GithubDiscoveryResponse(BaseModel):
    installation_id: int
    account_login: str
    total: int
    repositories: list[GithubRepoSelection]
    note: str = ""


class GithubSyncRequest(BaseModel):
    github_repo_ids: list[int] | None = Field(default=None, max_length=500)


class GithubSyncResponse(BaseModel):
    added: int
    updated: int
    total: int


# ----------------------------------------------------------------- repository
class RepositoryCreate(BaseModel):
    full_name: str = Field(
        min_length=3,
        max_length=255,
        description="owner/name, for example acme/payments-api",
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
    )
    description: str = Field(default="", max_length=2000)
    default_branch: str = Field(default="main", min_length=1, max_length=160)
    language: Literal["python", "javascript", "typescript", "java", "unknown"] = "unknown"
    is_private: bool = True
    is_demo: bool = False
    scanners: list[str] = Field(default_factory=list, max_length=40)
    scan_config: dict = Field(default_factory=dict)
    website_url: str | None = Field(default=None, max_length=2048)
    website_authorized: bool = False

    @field_validator("default_branch")
    @classmethod
    def _no_spaces(cls, value: str) -> str:
        if " " in value or value.startswith("-"):
            raise ValueError("Branch names cannot contain spaces or start with '-'.")
        return value


class RepositoryUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    default_branch: str | None = Field(default=None, min_length=1, max_length=160)
    status: Literal["active", "paused"] | None = None
    scan_enabled: bool | None = None
    scanners: list[str] | None = Field(default=None, max_length=40)
    scan_config: dict | None = None
    language: Literal["python", "javascript", "typescript", "java", "unknown"] | None = None
    website_url: str | None = Field(default=None, max_length=2048)
    website_authorized: bool | None = None


class RepositorySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    name: str
    owner: str
    description: str
    default_branch: str
    language: str
    status: str
    scan_enabled: bool
    is_private: bool
    is_demo: bool
    # Manifest files observed by real repository analysis; empty until a file
    # listing (GitHub tree sync or a runner workspace report) was available.
    detected_manifests: list[str] = []
    html_url: str | None
    last_scan_at: datetime | None
    website_url: str | None = None
    last_website_scan_at: datetime | None = None
    created_at: datetime
    open_findings: int = 0
    critical_findings: int = 0
    scans_7d: int = 0
    last_scan_status: str | None = None


class RepositoryDetail(RepositorySummary):
    scanners: list[str]
    scan_config: dict
    installation_id: uuid.UUID | None
    github_linked: bool
    website_authorized: bool = False
    website_scan_status: str | None = None
    findings_total: int = 0
    patches_awaiting_approval: int = 0
    capabilities: dict = Field(default_factory=dict)


# ----------------------------------------------------------------------- scan
class ScanRequest(BaseModel):
    mode: Literal["sandbox", "demo_fixture", "website_health"] = "sandbox"
    branch: str | None = Field(default=None, max_length=160)
    commit_sha: str | None = Field(default=None, max_length=64, pattern=r"^[0-9a-fA-F]{7,64}$")
    scanners: list[str] | None = Field(default=None, max_length=40)
    modules: list[str] | None = Field(default=None, max_length=12)
    reason: str = Field(default="manual scan", max_length=255)


class ScanExecutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    scanner: str
    status: str
    exit_code: int | None
    duration_ms: int | None
    result_count: int
    error: str | None
    scanner_version: str | None = None


class CodeArtifactResponse(BaseModel):
    """Metadata for one stored scan artifact (the file itself is downloaded)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    scan_job_id: uuid.UUID | None
    kind: str
    name: str
    sha256: str
    size_bytes: int
    created_at: datetime


class ScanJobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    repository_full_name: str = ""
    status: str
    trigger: str
    execution_mode: str
    branch: str
    commit_sha: str | None
    requested_scanners: list[str]
    progress: int
    attempts: int
    queued_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    blocked_reason: str | None
    error: str | None
    summary: dict
    is_demo: bool = False
    created_at: datetime
    audit_modules: list[str] = Field(default_factory=list)


class ScanBlockedCheck(BaseModel):
    scanner: str
    status: str = "blocked"
    reason: str


class ScanJobDetail(ScanJobSummary):
    requested_by: ActorRef | None = None
    executions: list[ScanExecutionResponse] = Field(default_factory=list)
    findings_created: int = 0
    findings_updated: int = 0
    stage: str = ""
    checks_total: int = 0
    checks_completed: int = 0
    blocked_checks: list[ScanBlockedCheck] = Field(default_factory=list)


class CodeCapabilities(BaseModel):
    """What this deployment can honestly do right now."""

    sandbox_execution: bool
    sandbox_reason: str
    demo_scans: bool
    github_configured: bool
    github_missing_settings: list[str]
    ai_investigation: bool
    ai_provider: str
    ai_note: str
    pull_requests: bool
    pull_request_reason: str
    artifact_storage: bool
    website_scanning: bool = True
    website_scanning_note: str = ""


class ScanTriggerResponse(BaseModel):
    job: ScanJobSummary
    deduplicated: bool = False
    capabilities: CodeCapabilities


# -------------------------------------------------------------------- finding
class FindingSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    repository_full_name: str = ""
    rule_id: str
    title: str
    category: str
    severity: str
    confidence: float
    kind: str
    status: str
    scanner: str
    file_path: str
    start_line: int | None
    end_line: int | None
    occurrence_count: int
    first_seen_at: datetime
    last_seen_at: datetime
    assigned_to: ActorRef | None = None
    is_demo: bool
    affected_layers: list[str] = Field(default_factory=list)
    primary_layer: str = ""
    business_impact: str = ""
    false_positive_considerations: list[str] = Field(default_factory=list)
    detection_source: str = ""

    @field_validator("title")
    @classmethod
    def _mask_title(cls, value: str) -> str:
        return _redact_text(value) or ""


class FindingOccurrenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    scan_job_id: uuid.UUID | None
    commit_sha: str | None
    branch: str
    file_path: str
    start_line: int | None
    snippet: str
    detected_at: datetime
    is_demo: bool

    @field_validator("snippet")
    @classmethod
    def _mask_snippet(cls, value: str) -> str:
        return _redact_text(value) or ""


class FindingEventResponse(BaseModel):
    id: uuid.UUID
    event_type: str
    message: str
    actor: ActorRef | None
    data: dict
    created_at: datetime


class FindingCommentResponse(BaseModel):
    id: uuid.UUID
    body: str
    author: ActorRef | None
    created_at: datetime


class SourceVerificationCreate(BaseModel):
    """Human-verified source location for a finding.

    This records what an engineer confirmed by reading the repository source
    (for example ``web/vercel.json`` line 40). It never modifies the target
    repository and never changes the finding's status or severity.
    """

    file_path: str = Field(min_length=1, max_length=500)
    start_line: int = Field(ge=1, le=1_000_000)
    end_line: int | None = Field(default=None, ge=1, le=1_000_000)
    commit_sha: str = Field(default="", max_length=64)
    repository_url: str = Field(default="", max_length=500)
    affected_directives: list[str] = Field(default_factory=list, max_length=12)
    token: str = Field(default="", max_length=40)
    script_execution_relaxed: bool | None = None
    verification_method: str = Field(default="", max_length=500)
    notes: str = Field(default="", max_length=4000)
    current_line: str = Field(default="", max_length=2000)
    recommended_line: str = Field(default="", max_length=2000)
    suggested_diff: str = Field(default="", max_length=20000)


class SourceVerificationResponse(BaseModel):
    verified: bool = True
    file_path: str
    start_line: int
    end_line: int | None = None
    commit_sha: str = ""
    repository_url: str = ""
    affected_directives: list[str] = Field(default_factory=list)
    token: str = ""
    script_execution_relaxed: bool | None = None
    verification_method: str = ""
    notes: str = ""
    current_line: str = ""
    recommended_line: str = ""
    suggested_diff: str = ""
    verified_by: ActorRef | None = None
    verified_at: datetime | None = None
    event_id: uuid.UUID | None = None


class FindingDetail(FindingSummary):
    description: str
    snippet: str
    evidence: dict
    remediation_hint: str
    branch: str
    commit_sha: str | None
    repository: RepositorySummary | None = None
    occurrences: list[FindingOccurrenceResponse] = Field(default_factory=list)
    events: list[FindingEventResponse] = Field(default_factory=list)
    comments: list[FindingCommentResponse] = Field(default_factory=list)
    patches: list[PatchSummary] = Field(default_factory=list)
    investigations: list[CodeInvestigationResponse] = Field(default_factory=list)
    source_verification: SourceVerificationResponse | None = None

    @field_validator("description", "snippet")
    @classmethod
    def _mask_texts(cls, value: str) -> str:
        return _redact_text(value) or ""

    @field_validator("evidence")
    @classmethod
    def _mask_evidence(cls, value: dict) -> dict:
        return _redact_evidence(value)


class FindingUpdate(BaseModel):
    status: Literal[
        "open", "triaged", "in_progress", "fixed", "false_positive", "wont_fix", "duplicate"
    ] | None = None
    severity: Severity | None = None
    assigned_to_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)


class FindingCommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class FindingBulkUpdate(BaseModel):
    finding_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    status: Literal["triaged", "in_progress", "fixed", "false_positive", "wont_fix"] | None = None
    assigned_to_id: uuid.UUID | None = None


# --------------------------------------------------------------- investigation
class CodeInvestigationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    finding_id: uuid.UUID
    status: str
    provider: str
    model: str
    summary: str
    root_cause: str
    reasoning: str
    confidence: float
    evidence: list
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    created_at: datetime
    ai_generated: bool = True
    affected_component: str = ""
    business_impact: str = ""
    recommended_remediation: str = ""
    validation_steps: list[str] = Field(default_factory=list)
    auto_remediation_safe: bool = False
    requires_manual_investigation: bool = False
    affected_layers: list[str] = Field(default_factory=list)
    analysis_mode: str = "deterministic"
    issue: str = ""
    why_happening: str = ""
    technical_root_cause: str = ""
    where_exactly: str = ""
    supporting_evidence: list[str] = Field(default_factory=list)
    security_impact: str = ""
    confidence_analysis: str = ""
    developer_action: list[str] = Field(default_factory=list)

    @field_validator("validation_steps", mode="before")
    @classmethod
    def _default_validation_steps(cls, value):
        return value or []


class CodeInvestigationRequest(BaseModel):
    focus: str | None = Field(default=None, max_length=500)


class CodeInvestigationSummary(CodeInvestigationResponse):
    """An investigation plus the labels needed to list it across repositories."""

    finding_title: str = ""
    repository_id: uuid.UUID | None = None
    repository_full_name: str = ""


# ---------------------------------------------------------------------- patch
class PatchFileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    path: str
    change_type: str
    additions: int
    deletions: int
    diff: str


class PatchValidationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    mode: str
    checks: list
    tests_status: str
    tests_run: int
    tests_failed: int
    output: str
    sandbox_runner: str | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


class PatchApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    comment: str
    acknowledged_tests_not_run: bool
    requested_by: ActorRef | None = None
    decided_by: ActorRef | None = None
    decided_at: datetime | None
    created_at: datetime


class PatchSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    repository_full_name: str = ""
    finding_id: uuid.UUID
    finding_title: str = ""
    status: str
    title: str
    summary: str
    branch_name: str
    base_commit_sha: str | None
    risk_level: str
    files_changed: int
    additions: int
    deletions: int
    generated_by: str
    provider: str
    validation_status: str | None
    validation_blocked: bool = False
    created_at: datetime


class PatchDetail(PatchSummary):
    diff: str
    rationale: str
    validation_summary: dict = Field(default_factory=dict)
    files: list[PatchFileResponse] = Field(default_factory=list)
    validations: list[PatchValidationResponse] = Field(default_factory=list)
    approvals: list[PatchApprovalResponse] = Field(default_factory=list)
    pull_request: PullRequestResponse | None = None
    capabilities: CodeCapabilities | None = None


class PatchCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    summary: str = Field(default="", max_length=4000)
    rationale: str = Field(default="", max_length=8000)
    diff: str = Field(min_length=10, max_length=500_000)
    base_commit_sha: str | None = Field(default=None, max_length=64)
    branch_name: str | None = Field(default=None, max_length=200)
    risk_level: RiskLevel = RiskLevel.MEDIUM
    generated_by: Literal["human", "agent"] = "human"
    provider: str = Field(default="", max_length=40)


class FixProposalRequest(BaseModel):
    """Ask the remediation workflow to propose a safe fix for one finding.

    ``file_content`` is the current text of the finding's file as supplied by
    the caller. It is treated as data only: never written to disk and never
    executed. High-risk domains and unsupported rules are refused.
    """

    instructions: str | None = Field(default=None, max_length=1000)
    file_content: str | None = Field(default=None, max_length=200_000)
    base_commit_sha: str | None = Field(default=None, max_length=64)


class PatchDecision(BaseModel):
    decision: Literal["approved", "rejected", "changes_requested"]
    comment: str = Field(default="", max_length=4000)
    acknowledge_tests_not_run: bool = False


# ------------------------------------------------------------- audit modules
class AuditCheck(BaseModel):
    key: str
    name: str
    status: Literal["supported", "requires_configuration", "unsupported"]
    mode: str = ""
    note: str = ""


class AuditModule(BaseModel):
    key: str
    name: str
    description: str
    layer: str
    status: Literal["supported", "partial", "requires_configuration", "unsupported"]
    checks: list[AuditCheck] = Field(default_factory=list)
    scanners: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    notes: str = ""


# ---------------------------------------------------------- website test
class WebsiteTestRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    authorized: bool = False


class WebsiteTestResponse(BaseModel):
    valid: bool
    normalized_url: str | None = None
    host: str | None = None
    authorization_confirmed: bool = False
    connection_test: Literal["passed_validation", "failed"] = "failed"
    reachability: str = "not_probed"
    eligible_for_website_audit: bool = False
    limitations: list[str] = Field(default_factory=list)
    note: str = ""
    error: str | None = None


class GithubConnectionTestResponse(BaseModel):
    configured: bool
    verified: bool
    installation_id: int
    account_login: str | None = None
    account_type: str | None = None
    permissions: dict = Field(default_factory=dict)
    repository_selection: str | None = None
    status: str = "unknown"
    last_synced_at: datetime | None = None
    message: str = ""


# ------------------------------------------------------- developer assistant
class DeveloperPromptResponse(BaseModel):
    finding_id: uuid.UUID
    rule_id: str
    title: str
    severity: str
    confidence: float
    category: str
    affected_layers: list[str] = Field(default_factory=list)
    primary_layer: str = ""
    analysis_mode: str = "deterministic"
    provider: str = "deterministic"
    ai_generated: bool = False
    recommended_solution: str = ""
    location_verified: bool = False
    location: str = ""
    source_verification: SourceVerificationResponse | None = None
    implementation_explanation: str = ""
    developer_prompt: str
    patch_available: bool = False
    suggested_patch: str | None = None
    patch_id: uuid.UUID | None = None
    test_cases: list[str] = Field(default_factory=list)
    validation_instructions: list[str] = Field(default_factory=list)
    regression_risk: str = ""
    limitations: list[str] = Field(default_factory=list)


# --------------------------------------------------------------- final report
class AuditReportFinding(BaseModel):
    finding_id: uuid.UUID
    rule_id: str
    title: str
    severity: str
    confidence: float
    category: str
    status: str
    scanner: str
    kind: str = "scanner"
    repository_full_name: str = ""
    affected_layers: list[str] = Field(default_factory=list)
    primary_layer: str = ""
    location: str = ""
    file_path: str = ""
    start_line: int | None = None
    end_line: int | None = None
    evidence: dict = Field(default_factory=dict)
    description: str = ""
    business_impact: str = ""
    false_positive_considerations: list[str] = Field(default_factory=list)
    detection_source: str = ""
    root_cause: str = ""
    developer_instructions: list[str] = Field(default_factory=list)
    recommended_remediation: str = ""
    suggested_fix: str | None = None
    validation_status: str = "not_started"
    last_seen_at: datetime


class AuditReportValidation(BaseModel):
    sandbox_available: bool
    sandbox_note: str
    static_only_note: str = ""
    patches_total: int = 0
    patches_blocked: int = 0
    patches_passed: int = 0
    patches_pending: int = 0


class AuditReportResponse(BaseModel):
    generated_at: datetime
    generated_by: str
    scope_repository_id: uuid.UUID | None = None
    scope_repository_full_name: str = ""
    targets: list[str] = Field(default_factory=list)
    executive_summary: str
    counts_by_severity: dict[str, int] = Field(default_factory=dict)
    counts_by_layer: dict[str, int] = Field(default_factory=dict)
    counts_by_status: dict[str, int] = Field(default_factory=dict)
    findings: list[AuditReportFinding] = Field(default_factory=list)
    modules: list[AuditModule] = Field(default_factory=list)
    unsupported_checks: list[str] = Field(default_factory=list)
    validation: AuditReportValidation
    recommendations: list[str] = Field(default_factory=list)
    residual_risks: list[str] = Field(default_factory=list)
    markdown: str


# ------------------------------------------------------------------------- PR
class PullRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    patch_id: uuid.UUID
    finding_id: uuid.UUID
    status: str
    number: int | None
    url: str | None
    head_branch: str
    base_branch: str
    title: str
    body: str
    blocked_reason: str | None
    error: str | None
    created_at: datetime
    last_synced_at: datetime | None


class PullRequestCreate(BaseModel):
    base_branch: str | None = Field(default=None, max_length=160)
    title: str | None = Field(default=None, max_length=255)
    body: str | None = Field(default=None, max_length=20000)
    # AgentOps does not generate patch diffs or push branches. Set this only
    # after the validated fix branch has been pushed to GitHub by an authorized
    # engineer or CI job. It is a preflight assertion, not proof: the server
    # still verifies the branch exists on GitHub before creating the PR.
    head_branch_ready: bool = False


# -------------------------------------------------------------------- summary
class CodeAuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: str | None
    description: str
    actor_label: str
    data: dict
    created_at: datetime


class CodeSummary(BaseModel):
    repositories: int
    repositories_active: int
    repositories_demo: int
    repositories_by_language: dict[str, int]
    scans_24h: int
    scans_queued: int
    scans_failed_24h: int
    last_scan_at: datetime | None
    findings_open: int
    findings_critical: int
    findings_high: int
    findings_by_severity: dict[str, int]
    findings_by_status: dict[str, int]
    findings_by_scanner: dict[str, int]
    patches_pending_approval: int
    patches_total: int
    pull_requests_open: int
    installations: int
    capabilities: CodeCapabilities


class CodeFindingSummaryPoint(BaseModel):
    day: str
    opened: int
    fixed: int


class CodeTrendResponse(BaseModel):
    window_days: int
    points: list[CodeFindingSummaryPoint]


# Resolve forward references declared above (patches inside findings, PR inside
# patches). Pydantic resolves lazily, but an explicit rebuild fails loudly here
# instead of at the first request.
FindingDetail.model_rebuild()
PatchDetail.model_rebuild()


__all__ = [
    "ActorRef",
    "AuditCheck",
    "AuditModule",
    "AuditReportFinding",
    "AuditReportResponse",
    "AuditReportValidation",
    "CodeAuditEventResponse",
    "CodeCapabilities",
    "CodeInvestigationRequest",
    "CodeInvestigationResponse",
    "CodeInvestigationSummary",
    "CodeSummary",
    "CodeTrendResponse",
    "DeveloperPromptResponse",
    "FindingBulkUpdate",
    "FindingCommentCreate",
    "FindingCommentResponse",
    "FindingDetail",
    "FindingEventResponse",
    "FindingOccurrenceResponse",
    "FindingSummary",
    "FindingUpdate",
    "FixProposalRequest",
    "GithubConnectionTestResponse",
    "GithubDiscoveryResponse",
    "GithubInstallRequest",
    "GithubInstallationResponse",
    "GithubRepoSelection",
    "GithubStatus",
    "GithubSyncRequest",
    "GithubSyncResponse",
    "PatchApprovalResponse",
    "PatchCreate",
    "PatchDecision",
    "PatchDetail",
    "PatchFileResponse",
    "PatchSummary",
    "PatchValidationResponse",
    "PullRequestCreate",
    "PullRequestResponse",
    "RepositoryCreate",
    "RepositoryDetail",
    "RepositorySummary",
    "RepositoryUpdate",
    "ScanBlockedCheck",
    "ScanExecutionResponse",
    "ScanJobDetail",
    "ScanJobSummary",
    "ScanRequest",
    "ScanTriggerResponse",
    "WebsiteTestRequest",
    "WebsiteTestResponse",
]
