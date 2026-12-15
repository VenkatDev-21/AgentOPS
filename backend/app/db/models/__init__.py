"""Import every model so that ``Base.metadata`` is complete.

Alembic and ``init_db()`` both rely on this module being imported.
"""

from app.db.models.agent import AgentRun, AgentStep, EvidenceItem
from app.db.models.audit import AuditEvent, LLMUsageRecord
from app.db.models.base import Base
from app.db.models.code import (
    CodeAgentRun,
    CodeInvestigation,
    Finding,
    FindingComment,
    FindingEvent,
    FindingOccurrence,
    GithubInstallation,
    PatchApproval,
    PatchFile,
    PatchProposal,
    PatchValidation,
    PullRequestRecord,
    Repository,
    RepositoryAccess,
    RepositoryAuditEvent,
    ScanExecution,
    ScanJob,
    WebhookEvent,
)
from app.db.models.identity import Organization, Role, User, user_roles
from app.db.models.incident import Alert, Incident, IncidentEvent
from app.db.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.db.models.log import LogEvent, LogSource
from app.db.models.remediation import (
    ActionExecution,
    Approval,
    RemediationAction,
    RemediationPlan,
)
from app.db.models.report import IncidentReport
from app.db.models.service import Service, ServiceDependency

__all__ = [
    "Base",
    "Organization",
    "Role",
    "User",
    "user_roles",
    "Service",
    "ServiceDependency",
    "Incident",
    "IncidentEvent",
    "Alert",
    "LogSource",
    "LogEvent",
    "AgentRun",
    "AgentStep",
    "EvidenceItem",
    "KnowledgeDocument",
    "KnowledgeChunk",
    "RemediationPlan",
    "RemediationAction",
    "Approval",
    "ActionExecution",
    "IncidentReport",
    "AuditEvent",
    "LLMUsageRecord",
    "GithubInstallation",
    "Repository",
    "RepositoryAccess",
    "RepositoryAuditEvent",
    "ScanJob",
    "ScanExecution",
    "Finding",
    "FindingOccurrence",
    "FindingEvent",
    "FindingComment",
    "CodeInvestigation",
    "CodeAgentRun",
    "PatchProposal",
    "PatchFile",
    "PatchValidation",
    "PatchApproval",
    "PullRequestRecord",
    "WebhookEvent",
]
