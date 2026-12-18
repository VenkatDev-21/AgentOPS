"""Domain enumerations shared by models, schemas and agents.

Stored in the database as short strings so that migrations stay simple and the
values remain readable in SQL. Pydantic validates incoming API payloads against
these enums, so invalid states cannot be persisted through the API.
"""

from __future__ import annotations

from enum import StrEnum


class RoleName(StrEnum):
    """The two product roles. Administrators manage the organization;
    engineers (labelled "Developer" in the UI) run analyses and propose fixes."""

    ADMIN = "admin"
    ENGINEER = "engineer"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


# Lower number = more urgent, used for sorting and heap prioritisation.
SEVERITY_WEIGHT: dict[str, int] = {
    Severity.CRITICAL: 1,
    Severity.HIGH: 2,
    Severity.MEDIUM: 3,
    Severity.LOW: 4,
    Severity.INFO: 5,
}


class IncidentStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    INVESTIGATING = "investigating"
    AWAITING_APPROVAL = "awaiting_approval"
    REMEDIATING = "remediating"
    VERIFYING = "verifying"
    RESOLVED = "resolved"
    CLOSED = "closed"
    FAILED = "failed"


ACTIVE_INCIDENT_STATUSES: tuple[str, ...] = (
    IncidentStatus.OPEN,
    IncidentStatus.ACKNOWLEDGED,
    IncidentStatus.INVESTIGATING,
    IncidentStatus.AWAITING_APPROVAL,
    IncidentStatus.REMEDIATING,
    IncidentStatus.VERIFYING,
)


class ServiceStatus(StrEnum):
    OPERATIONAL = "operational"
    DEGRADED = "degraded"
    DOWN = "down"
    UNKNOWN = "unknown"


class ServiceEnvironment(StrEnum):
    PRODUCTION = "production"
    STAGING = "staging"
    DEVELOPMENT = "development"
    SIMULATION = "simulation"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class AlertStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class LogSourceStatus(StrEnum):
    PENDING = "pending"
    PARSED = "parsed"
    PARTIAL = "partial"
    FAILED = "failed"


class AgentRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentName(StrEnum):
    ORCHESTRATOR = "orchestrator"
    INTAKE = "intake"
    INVESTIGATION = "investigation"
    ROOT_CAUSE = "root_cause"
    REMEDIATION_PLANNER = "remediation_planner"
    ACTION = "action"
    VERIFICATION = "verification"
    REPORTING = "reporting"


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    WAITING_APPROVAL = "waiting_approval"
    CANCELLED = "cancelled"


class PlanStatus(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    PARTIALLY_APPROVED = "partially_approved"
    REJECTED = "rejected"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ActionStatus(StrEnum):
    PENDING = "pending"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTING = "executing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CHANGES_REQUESTED = "changes_requested"
    EXPIRED = "expired"


class ExecutionStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class VerificationOutcome(StrEnum):
    RECOVERED = "recovered"
    PARTIALLY_RECOVERED = "partially_recovered"
    NOT_RECOVERED = "not_recovered"
    INCONCLUSIVE = "inconclusive"


class DocumentStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class ReportStatus(StrEnum):
    DRAFT = "draft"
    GENERATED = "generated"
    FAILED = "failed"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ActorType(StrEnum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"


# ---------------------------------------------------------------------------
# Code Intelligence domain
# ---------------------------------------------------------------------------
class RepositoryStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    DISCONNECTED = "disconnected"


class RepositoryAccessLevel(StrEnum):
    READ = "read"
    WRITE = "write"
    ADMIN = "admin"


class ScanTrigger(StrEnum):
    MANUAL = "manual"
    WEBHOOK = "webhook"
    SCHEDULE = "schedule"


class ScanExecutionMode(StrEnum):
    """Where a scan runs.

    ``sandbox`` requires the isolated runner. ``demo_fixture`` replays a
    recorded scanner payload and is always labelled as synthetic in the API.
    ``website_health`` runs bounded, SSRF-protected HTTP probes against an
    explicitly authorized website URL.
    """

    SANDBOX = "sandbox"
    DEMO_FIXTURE = "demo_fixture"
    WEBSITE_HEALTH = "website_health"


class ScanJobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


ACTIVE_SCAN_STATUSES: tuple[str, ...] = (ScanJobStatus.QUEUED, ScanJobStatus.RUNNING)


class ScanExecutionStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class FindingKind(StrEnum):
    """Provenance of a finding. Never conflate these three."""

    SCANNER = "scanner"
    AI_HYPOTHESIS = "ai_hypothesis"
    MANUAL = "manual"


class FindingStatus(StrEnum):
    OPEN = "open"
    TRIAGED = "triaged"
    IN_PROGRESS = "in_progress"
    FIXED = "fixed"
    FALSE_POSITIVE = "false_positive"
    WONT_FIX = "wont_fix"
    DUPLICATE = "duplicate"


OPEN_FINDING_STATUSES: tuple[str, ...] = (
    FindingStatus.OPEN,
    FindingStatus.TRIAGED,
    FindingStatus.IN_PROGRESS,
)


class PatchStatus(StrEnum):
    DRAFT = "draft"
    PENDING_VALIDATION = "pending_validation"
    VALIDATION_FAILED = "validation_failed"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class PatchValidationStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PASSED = "passed"
    PARTIAL = "partial"
    FAILED = "failed"
    BLOCKED = "blocked"


class PatchApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CHANGES_REQUESTED = "changes_requested"


class PullRequestStatus(StrEnum):
    BLOCKED = "blocked"
    OPEN = "open"
    CLOSED = "closed"
    MERGED = "merged"
    FAILED = "failed"


class WebhookStatus(StrEnum):
    RECEIVED = "received"
    PROCESSED = "processed"
    IGNORED = "ignored"
    DUPLICATE = "duplicate"
    FAILED = "failed"


class CodeInvestigationStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ActorRole(StrEnum):
    """Role required to authorise an approval decision."""

    ADMIN = "admin"
    ENGINEER = "engineer"
