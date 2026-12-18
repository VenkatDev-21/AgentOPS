"""Code Intelligence endpoints.

Every route authenticates, applies organization scoping in the service layer,
and never reports a capability the deployment does not have. Read routes are
open to authenticated organization members; mutations require a developer;
connection and policy changes require an administrator.
"""

from __future__ import annotations

import json
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import FileResponse, RedirectResponse

from app.api.deps import AdminUser, CurrentUser, DbSession, OperatorUser
from app.core.config import settings
from app.core.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
    UnprocessableError,
)
from app.db.models.identity import User
from app.scanners.demo_fixtures import DEMO_BUNDLES
from app.scanners.registry import registry
from app.schemas.code_intelligence import (
    AuditModule,
    AuditReportResponse,
    CodeArtifactResponse,
    CodeAuditEventResponse,
    CodeCapabilities,
    CodeInvestigationRequest,
    CodeInvestigationResponse,
    CodeInvestigationSummary,
    CodeSummary,
    CodeTrendResponse,
    DeveloperPromptResponse,
    FindingBulkUpdate,
    FindingCommentCreate,
    FindingCommentResponse,
    FindingDetail,
    FindingSummary,
    FindingUpdate,
    FixProposalRequest,
    GithubConnectionTestResponse,
    GithubDiscoveryResponse,
    GithubInstallationResponse,
    GithubInstallRequest,
    GithubStatus,
    GithubSyncRequest,
    GithubSyncResponse,
    PatchCreate,
    PatchDecision,
    PatchDetail,
    PatchSummary,
    PullRequestCreate,
    PullRequestResponse,
    RepositoryCreate,
    RepositoryDetail,
    RepositorySummary,
    RepositoryUpdate,
    ScanJobDetail,
    ScanJobSummary,
    ScanRequest,
    ScanTriggerResponse,
    SourceVerificationCreate,
    SourceVerificationResponse,
    WebsiteTestRequest,
    WebsiteTestResponse,
)
from app.schemas.common import Page
from app.services import audit_modules
from app.services.artifact_service import ArtifactStore
from app.services.audit_report_service import AuditReportService
from app.services.code_capabilities import capabilities
from app.services.code_finding_service import CodeFindingService
from app.services.code_repository_service import CodeRepositoryService
from app.services.connection_service import test_website
from app.services.developer_assistant import DeveloperAssistantService
from app.services.github_service import (
    GithubService,
    decode_install_state,
    require_valid_webhook_signature,
)

router = APIRouter(prefix="/code", tags=["code-intelligence"])


# --------------------------------------------------------------------- overview
@router.get("/summary", response_model=CodeSummary, summary="Code intelligence summary")
def code_summary(user: CurrentUser, db: DbSession) -> CodeSummary:
    return CodeRepositoryService(db).summary(user)


@router.get("/trend", response_model=CodeTrendResponse, summary="Finding trend")
def code_trend(
    user: CurrentUser,
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=90)] = 14,
) -> CodeTrendResponse:
    return CodeRepositoryService(db).trend(user, days)


@router.get("/capabilities", response_model=CodeCapabilities, summary="What this deployment supports")
def code_capabilities(user: CurrentUser) -> CodeCapabilities:
    return capabilities()


@router.get(
    "/audit-modules",
    response_model=list[AuditModule],
    summary="Audit scope modules with honest check availability",
)
def list_audit_modules(user: CurrentUser) -> list[AuditModule]:
    return audit_modules.catalog()


@router.post(
    "/website-test",
    response_model=WebsiteTestResponse,
    summary="Validate a website target before registering it",
)
def website_connection_test(payload: WebsiteTestRequest, user: AdminUser) -> WebsiteTestResponse:
    del user  # authorization enforced; the validation itself performs no network I/O
    return test_website(payload)


@router.get("/scanners", summary="Scanner catalog with honest availability")
def list_scanners(user: CurrentUser) -> list[dict[str, Any]]:
    """The registry plus what this deployment can actually do.

    ``available`` is true only when an isolated runner is configured: without
    one no real scanner runs anywhere in this process. ``demo_fixture`` marks
    the scanners for which synthetic replay data exists, so the UI can label
    demo findings instead of implying a real tool ran.
    """
    sandbox_ready = settings.sandbox_available
    demo_scanners = {
        bundle.scanner for bundles in DEMO_BUNDLES.values() for bundle in bundles
    }
    return [
        {
            "key": spec.key,
            "name": spec.name,
            "languages": list(spec.languages),
            "category": spec.category,
            "command": list(spec.command),
            "config_files": list(spec.config_files),
            "produces": spec.produces,
            "requires_network": spec.requires_network,
            "notes": spec.notes,
            "version_command": list(spec.version_command),
            "available": sandbox_ready,
            "demo_fixture": spec.key in demo_scanners,
        }
        for spec in registry.all()
    ]


@router.get("/settings", summary="Scanning, sandbox and integration settings")
def code_settings(user: AdminUser) -> dict[str, Any]:
    return {
        "capabilities": capabilities().model_dump(),
        "scanners": [
            {
                "key": spec.key,
                "name": spec.name,
                "languages": list(spec.languages),
                "category": spec.category,
                "command": list(spec.command),
                "config_files": list(spec.config_files),
                "produces": spec.produces,
                "requires_network": spec.requires_network,
                "notes": spec.notes,
            }
            for spec in registry.all()
        ],
        "limits": {
            "scan_lease_seconds": settings.code_scan_lease_seconds,
            "scan_max_attempts": settings.code_scan_max_attempts,
            "worker_poll_seconds": settings.code_worker_poll_seconds,
            "demo_scans_enabled": settings.code_demo_scans_enabled,
        },
        "artifacts": {
            "available": settings.artifact_store_available,
            "retention_days": settings.code_artifact_retention_days,
            "max_bytes": settings.code_artifact_max_bytes,
        },
        "sandbox": {
            "execution_enabled": settings.sandbox_execution_enabled,
            "available": settings.sandbox_available,
            "image": settings.sandbox_image,
            "timeout_seconds": settings.sandbox_timeout_seconds,
            "memory_mb": settings.sandbox_memory_mb,
            "cpu_limit": settings.sandbox_cpu_limit,
            "network_disabled": settings.sandbox_network_disabled,
        },
        "github": {
            "configured": settings.github_configured,
            "missing_settings": settings.github_missing_settings,
            "webhook_path": f"{settings.api_v1_prefix}/code/github/webhook",
        },
    }


# ----------------------------------------------------------------- repositories
@router.get("/repositories", response_model=Page[RepositorySummary], summary="List repositories")
def list_repositories(
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=160)] = None,
    repo_status: Annotated[list[str] | None, Query(alias="status")] = None,
    language: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[RepositorySummary]:
    return CodeRepositoryService(db).list_repositories(
        user,
        query=q,
        status=repo_status,
        language=language,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/repositories",
    response_model=RepositoryDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Register a repository",
)
def create_repository(
    payload: RepositoryCreate, request: Request, user: AdminUser, db: DbSession
) -> RepositoryDetail:
    return CodeRepositoryService(db).create_repository(user, payload, request)


@router.get(
    "/repositories/{repository_id}", response_model=RepositoryDetail, summary="Repository detail"
)
def get_repository(
    repository_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> RepositoryDetail:
    return CodeRepositoryService(db).get_repository(user, repository_id)


@router.patch(
    "/repositories/{repository_id}",
    response_model=RepositoryDetail,
    summary="Update repository policy",
)
def update_repository(
    repository_id: uuid.UUID,
    payload: RepositoryUpdate,
    request: Request,
    user: AdminUser,
    db: DbSession,
) -> RepositoryDetail:
    return CodeRepositoryService(db).update_repository(user, repository_id, payload, request)


@router.post(
    "/repositories/{repository_id}/disconnect",
    response_model=RepositoryDetail,
    summary="Disconnect a repository",
)
def disconnect_repository(
    repository_id: uuid.UUID, request: Request, user: AdminUser, db: DbSession
) -> RepositoryDetail:
    return CodeRepositoryService(db).disconnect_repository(user, repository_id, request)


@router.post(
    "/repositories/{repository_id}/scans",
    response_model=ScanTriggerResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a scan",
)
def trigger_scan(
    repository_id: uuid.UUID,
    payload: ScanRequest,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> ScanTriggerResponse:
    return CodeRepositoryService(db).trigger_scan(user, repository_id, payload, request)


@router.get(
    "/repositories/{repository_id}/scans",
    response_model=Page[ScanJobSummary],
    summary="Scan history for one repository",
)
def list_repository_scans(
    repository_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    scan_status: Annotated[list[str] | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[ScanJobSummary]:
    return CodeRepositoryService(db).list_scans(
        user,
        repository_id=repository_id,
        status=scan_status,
        page=page,
        page_size=page_size,
    )


# ------------------------------------------------------------------------ scans
@router.get("/scans", response_model=Page[ScanJobSummary], summary="Scan history")
def list_scans(
    user: CurrentUser,
    db: DbSession,
    repository_id: uuid.UUID | None = None,
    scan_status: Annotated[list[str] | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[ScanJobSummary]:
    return CodeRepositoryService(db).list_scans(
        user,
        repository_id=repository_id,
        status=scan_status,
        page=page,
        page_size=page_size,
    )


@router.get("/scans/{job_id}", response_model=ScanJobDetail, summary="Scan detail")
def get_scan(job_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ScanJobDetail:
    return CodeRepositoryService(db).get_scan(user, job_id)


@router.post("/scans/{job_id}/cancel", response_model=ScanJobDetail, summary="Cancel a scan")
def cancel_scan(
    job_id: uuid.UUID, request: Request, user: OperatorUser, db: DbSession
) -> ScanJobDetail:
    return CodeRepositoryService(db).cancel_scan(user, job_id, request)


@router.get(
    "/scans/{job_id}/artifacts",
    response_model=list[CodeArtifactResponse],
    summary="Artifacts stored for a scan",
)
def list_scan_artifacts(
    job_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> list[CodeArtifactResponse]:
    return [
        CodeArtifactResponse.model_validate(item)
        for item in ArtifactStore(db).list_for_job(user, job_id)
    ]


@router.get("/artifacts/{artifact_id}", summary="Download a scan artifact")
def download_artifact(artifact_id: uuid.UUID, user: CurrentUser, db: DbSession) -> FileResponse:
    artifact, path = ArtifactStore(db).open_path(user, artifact_id)
    return FileResponse(path, media_type="application/octet-stream", filename=artifact.name)


# --------------------------------------------------------------------- findings
@router.get("/findings", response_model=Page[FindingSummary], summary="Search findings")
def list_findings(
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=160)] = None,
    repository_id: uuid.UUID | None = None,
    severity: Annotated[list[str] | None, Query()] = None,
    finding_status: Annotated[list[str] | None, Query(alias="status")] = None,
    scanner: Annotated[list[str] | None, Query()] = None,
    category: Annotated[list[str] | None, Query()] = None,
    layer: Annotated[list[str] | None, Query()] = None,
    kind: Annotated[list[str] | None, Query()] = None,
    assigned_to_id: uuid.UUID | None = None,
    open_only: bool = False,
    sort: Annotated[str, Query(pattern="^(newest|oldest|severity)$")] = "newest",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> Page[FindingSummary]:
    return CodeFindingService(db).list_findings(
        user,
        query=q,
        repository_id=repository_id,
        severity=severity,
        status=finding_status,
        scanner=scanner,
        category=category,
        layer=layer,
        kind=kind,
        assigned_to_id=assigned_to_id,
        open_only=open_only,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.post("/findings/bulk", summary="Bulk update findings")
def bulk_update_findings(
    payload: FindingBulkUpdate, request: Request, user: OperatorUser, db: DbSession
) -> dict[str, int]:
    return CodeFindingService(db).bulk_update(user, payload, request)


@router.get("/findings/{finding_id}", response_model=FindingDetail, summary="Finding detail")
def get_finding(finding_id: uuid.UUID, user: CurrentUser, db: DbSession) -> FindingDetail:
    return CodeFindingService(db).get_finding(user, finding_id)


@router.patch("/findings/{finding_id}", response_model=FindingDetail, summary="Update a finding")
def update_finding(
    finding_id: uuid.UUID,
    payload: FindingUpdate,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> FindingDetail:
    return CodeFindingService(db).update_finding(user, finding_id, payload, request)


@router.post(
    "/findings/{finding_id}/comments",
    response_model=FindingCommentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Comment on a finding",
)
def comment_on_finding(
    finding_id: uuid.UUID,
    payload: FindingCommentCreate,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> FindingCommentResponse:
    return CodeFindingService(db).add_comment(user, finding_id, payload, request)


@router.post(
    "/findings/{finding_id}/investigate",
    response_model=CodeInvestigationResponse,
    summary="Investigate a finding",
)
def investigate_finding(
    finding_id: uuid.UUID,
    payload: CodeInvestigationRequest,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> CodeInvestigationResponse:
    return CodeFindingService(db).investigate(user, finding_id, payload, request)


@router.post(
    "/findings/{finding_id}/source-verification",
    response_model=SourceVerificationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a human-verified source location for a finding",
)
def record_source_verification(
    finding_id: uuid.UUID,
    payload: SourceVerificationCreate,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> SourceVerificationResponse:
    return CodeFindingService(db).record_source_verification(user, finding_id, payload, request)


@router.post(
    "/findings/{finding_id}/developer-prompt",
    response_model=DeveloperPromptResponse,
    summary="Generate a deterministic developer fix prompt",
)
def developer_prompt(
    finding_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> DeveloperPromptResponse:
    return DeveloperAssistantService(db).generate(user, finding_id)


@router.get(
    "/reports/audit",
    response_model=AuditReportResponse,
    summary="Generate the final audit report",
)
def audit_report(
    user: CurrentUser,
    db: DbSession,
    repository_id: uuid.UUID | None = None,
) -> AuditReportResponse:
    return AuditReportService(db).build(user, repository_id)


@router.post(
    "/findings/{finding_id}/patches",
    response_model=PatchDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Propose a patch for a finding",
)
def create_patch(
    finding_id: uuid.UUID,
    payload: PatchCreate,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> PatchDetail:
    return CodeFindingService(db).create_patch(user, finding_id, payload, request)


@router.post(
    "/findings/{finding_id}/fix-proposals",
    response_model=PatchDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Run the remediation workflow and propose a safe fix",
)
def generate_fix_proposal(
    finding_id: uuid.UUID,
    payload: FixProposalRequest,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> PatchDetail:
    return CodeFindingService(db).generate_fix_proposal(user, finding_id, payload, request)


# ------------------------------------------------------------------ investigations
@router.get(
    "/investigations",
    response_model=Page[CodeInvestigationSummary],
    summary="List investigations",
)
def list_investigations(
    user: CurrentUser,
    db: DbSession,
    repository_id: uuid.UUID | None = None,
    finding_id: uuid.UUID | None = None,
    investigation_status: Annotated[list[str] | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[CodeInvestigationSummary]:
    return CodeFindingService(db).list_investigations(
        user,
        repository_id=repository_id,
        finding_id=finding_id,
        status=investigation_status,
        page=page,
        page_size=page_size,
    )


# ----------------------------------------------------------------------- patches
@router.get("/patches", response_model=Page[PatchSummary], summary="List patches")
def list_patches(
    user: CurrentUser,
    db: DbSession,
    repository_id: uuid.UUID | None = None,
    finding_id: uuid.UUID | None = None,
    patch_status: Annotated[list[str] | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[PatchSummary]:
    return CodeFindingService(db).list_patches(
        user,
        repository_id=repository_id,
        finding_id=finding_id,
        status=patch_status,
        page=page,
        page_size=page_size,
    )


@router.get("/patches/{patch_id}", response_model=PatchDetail, summary="Patch detail")
def get_patch(patch_id: uuid.UUID, user: CurrentUser, db: DbSession) -> PatchDetail:
    return CodeFindingService(db).get_patch(user, patch_id)


@router.post(
    "/patches/{patch_id}/validate",
    response_model=PatchDetail,
    summary="Re-run static validation",
)
def validate_patch(
    patch_id: uuid.UUID, request: Request, user: OperatorUser, db: DbSession
) -> PatchDetail:
    return CodeFindingService(db).revalidate_patch(user, patch_id, request)


@router.post(
    "/patches/{patch_id}/decision", response_model=PatchDetail, summary="Approve or reject a patch"
)
def decide_patch(
    patch_id: uuid.UUID,
    payload: PatchDecision,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> PatchDetail:
    return CodeFindingService(db).decide_patch(user, patch_id, payload, request)


@router.post(
    "/patches/{patch_id}/pull-request",
    response_model=PullRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Open a pull request for an approved patch",
)
def open_pull_request(
    patch_id: uuid.UUID,
    payload: PullRequestCreate,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> PullRequestResponse:
    return CodeFindingService(db).request_pull_request(user, patch_id, payload, request)


# ----------------------------------------------------------------- pull requests
@router.get(
    "/pull-requests", response_model=Page[PullRequestResponse], summary="List pull requests"
)
def list_pull_requests(
    user: CurrentUser,
    db: DbSession,
    repository_id: uuid.UUID | None = None,
    pr_status: Annotated[list[str] | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[PullRequestResponse]:
    return CodeFindingService(db).list_pull_requests(
        user,
        repository_id=repository_id,
        status=pr_status,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/pull-requests/{pr_id}", response_model=PullRequestResponse, summary="Pull request detail"
)
def get_pull_request(pr_id: uuid.UUID, user: CurrentUser, db: DbSession) -> PullRequestResponse:
    return CodeFindingService(db).get_pull_request(user, pr_id)


# ------------------------------------------------------------------------ audit
@router.get(
    "/audit", response_model=Page[CodeAuditEventResponse], summary="Repository audit trail"
)
def list_code_audit(
    user: CurrentUser,
    db: DbSession,
    repository_id: uuid.UUID | None = None,
    action: Annotated[str | None, Query(max_length=80)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 30,
) -> Page[CodeAuditEventResponse]:
    return CodeFindingService(db).list_audit(
        user,
        repository_id=repository_id,
        action=action,
        page=page,
        page_size=page_size,
    )


# ----------------------------------------------------------------------- github
@router.get("/github/status", response_model=GithubStatus, summary="GitHub App status")
def github_status(user: AdminUser, db: DbSession) -> GithubStatus:
    return GithubStatus.model_validate(GithubService(db).status(user))


@router.get(
    "/github/installations",
    response_model=list[GithubInstallationResponse],
    summary="List GitHub installations",
)
def list_installations(user: AdminUser, db: DbSession) -> list[GithubInstallationResponse]:
    return [
        GithubInstallationResponse.model_validate(item)
        for item in GithubService(db).list_installations(user)
    ]


@router.post(
    "/github/installations",
    response_model=GithubInstallationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Verify and store an installation",
)
def connect_installation(
    payload: GithubInstallRequest, request: Request, user: AdminUser, db: DbSession
) -> GithubInstallationResponse:
    installation = GithubService(db).connect_installation(user, payload.installation_id, request)
    return GithubInstallationResponse.model_validate(installation)


@router.post(
    "/github/installations/{installation_id}/test",
    response_model=GithubConnectionTestResponse,
    summary="Test a GitHub installation connection",
)
def test_installation(
    installation_id: int, user: AdminUser, db: DbSession
) -> GithubConnectionTestResponse:
    return GithubConnectionTestResponse.model_validate(
        GithubService(db).test_installation(user, installation_id)
    )


@router.delete(
    "/github/installations/{installation_id}",
    response_model=GithubInstallationResponse,
    summary="Revoke an installation",
)
def disconnect_installation(
    installation_id: int, user: AdminUser, db: DbSession
) -> GithubInstallationResponse:
    installation = GithubService(db).disconnect_installation(user, installation_id)
    return GithubInstallationResponse.model_validate(installation)


@router.get(
    "/github/installations/{installation_id}/repositories",
    response_model=GithubDiscoveryResponse,
    summary="Discover repositories granted to an installation",
)
def discover_repositories(
    installation_id: int, user: AdminUser, db: DbSession
) -> GithubDiscoveryResponse:
    return GithubDiscoveryResponse.model_validate(
        GithubService(db).discover(user, installation_id)
    )


@router.post(
    "/github/installations/{installation_id}/sync",
    response_model=GithubSyncResponse,
    summary="Import selected repositories",
)
def sync_repositories(
    installation_id: int,
    payload: GithubSyncRequest,
    user: AdminUser,
    db: DbSession,
) -> GithubSyncResponse:
    return GithubSyncResponse.model_validate(
        GithubService(db).sync_repositories(user, installation_id, payload.github_repo_ids)
    )


@router.get(
    "/github/callback",
    summary="GitHub App installation callback",
    include_in_schema=True,
    response_class=Response,
)
def github_callback(
    db: DbSession,
    installation_id: int,
    state: str | None = None,
    setup_action: str = "install",
) -> Response:
    """GitHub redirects the browser here after installation.

    There is no bearer token on a redirect, so the owning user is taken from a
    signed, short-lived ``state`` value and the installation is verified against
    the GitHub API before anything is stored.
    """
    del setup_action  # recorded by GitHub; connection always performs a live check
    target = f"{settings.frontend_origin.rstrip('/')}/code/github"
    if not state:
        return RedirectResponse(f"{target}?github=error&reason=missing_state", status_code=303)

    try:
        user_id, organization_id = decode_install_state(db, state)
    except AuthenticationError:
        return RedirectResponse(
            f"{target}?github=error&reason=invalid_state", status_code=303
        )

    user = db.get(User, user_id)
    if user is None or not user.is_active or user.organization_id != organization_id:
        return RedirectResponse(f"{target}?github=error&reason=unknown_user", status_code=303)

    try:
        GithubService(db).connect_installation(user, installation_id)
    except (ServiceUnavailableError, NotFoundError, ConflictError) as exc:
        reason = str(exc)[:160].replace(" ", "-")
        return RedirectResponse(f"{target}?github=error&reason={reason}", status_code=303)

    return RedirectResponse(
        f"{target}?github=connected&installation_id={installation_id}", status_code=303
    )


@router.post("/github/webhook", summary="GitHub webhook receiver", include_in_schema=True)
async def github_webhook(request: Request, db: DbSession) -> dict[str, Any]:
    body = await request.body()
    signature = request.headers.get("x-hub-signature-256")
    # Verify the signature over the raw bytes before parsing anything, so a
    # malformed or forged body never reaches JSON decoding or a database query.
    require_valid_webhook_signature(body, signature)
    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError as exc:
        raise UnprocessableError("Webhook payload is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise UnprocessableError("Webhook payload must be a JSON object.")

    record = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event=request.headers.get("x-github-event", ""),
        delivery_id=request.headers.get("x-github-delivery"),
        payload=payload,
    )
    return {"status": str(record.status), "event": record.event, "delivery_id": record.delivery_id}
