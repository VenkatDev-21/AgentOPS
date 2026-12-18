"""What this deployment can honestly do, derived from configuration."""

from __future__ import annotations

from app.core.config import settings
from app.llm.factory import provider_status
from app.schemas.code_intelligence import CodeCapabilities


def capabilities() -> CodeCapabilities:
    provider = provider_status()
    live_ai = bool(provider.get("live")) and bool(provider.get("configured"))
    sandbox = settings.sandbox_available
    github = settings.github_configured

    if sandbox:
        sandbox_reason = "An isolated runner is configured for scan and patch execution."
    elif not settings.sandbox_execution_enabled:
        sandbox_reason = (
            "SANDBOX_EXECUTION_ENABLED is false. Repository code is never executed on the "
            "API host; only demo fixtures can produce findings."
        )
    elif not settings.sandbox_runner_url:
        sandbox_reason = "SANDBOX_RUNNER_URL is not set, so no isolated runner is available."
    else:
        sandbox_reason = (
            "SANDBOX_RUNNER_TOKEN is not set, so the runner cannot be authenticated."
        )

    if live_ai:
        ai_note = f"{provider.get('provider')} / {provider.get('model')} is configured."
    else:
        ai_note = (
            "LLM_PROVIDER=mock. Code investigations use deterministic evidence analysis and "
            "are labelled accordingly; no language model is called."
        )

    if github:
        pr_reason = (
            "GitHub App credentials are configured. A pull request can only be opened for an "
            "approved patch after its fix branch is verified to exist on GitHub. AgentOps "
            "does not generate diffs or push branches automatically."
        )
    else:
        pr_reason = "GitHub App credentials are not configured: " + ", ".join(
            settings.github_missing_settings
        )

    return CodeCapabilities(
        sandbox_execution=sandbox,
        sandbox_reason=sandbox_reason,
        demo_scans=settings.code_demo_scans_enabled,
        github_configured=github,
        github_missing_settings=[] if github else settings.github_missing_settings,
        ai_investigation=live_ai,
        ai_provider=str(provider.get("provider")),
        ai_note=ai_note,
        pull_requests=github,
        pull_request_reason=pr_reason,
        artifact_storage=settings.artifact_store_available,
        website_scanning=True,
        website_scanning_note=(
            "Bounded HTTP probes from the scan worker against the authorized website URL and "
            "same-host discovered links/assets only. Browser console errors, authenticated pages "
            "and unrestricted crawling are not supported."
        ),
    )
