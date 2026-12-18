# Phase 2 Implementation Report — GitHub Integration and Application Logic Hardening

**Date:** 2026-12-15  
**Baseline:** `5088c1b` (`fix: harden GitHub webhook verification and add audit docs`)  
**State:** working-tree changes on top of `5088c1b` — uncommitted, not pushed, not deployed  
**Related documents:** `docs/GITHUB_INTEGRATION_VERIFICATION.md`, `docs/PRODUCTION_READINESS_GAPS.md`

Phase 2 completed all application-level GitHub integration work that can be done safely offline without a deployed sandbox runner, paid infrastructure, production data changes, or a production pull request. All changes are local and covered by automated tests that mock GitHub and Gemini HTTP layers.

## Constraints respected

- Sandbox execution remains disabled; no sandbox runner was deployed or faked.
- No untrusted repository code was executed; no fake worker or fake sandbox was added.
- No paid service was required or provisioned.
- No production data was read, modified, migrated, or seeded.
- No production pull request was created and no branch was pushed.
- No credential or secret value was printed, persisted in docs/tests, or logged.
- Nothing was committed, pushed, or deployed; pre-existing staged `README.md` and `docs/RENDER_DEPLOYMENT.md` were left untouched.

## Task 1 — Repository discovery and synchronization

Inspected `GithubService.discover`, `sync_repositories`, `_upsert_repository`, `_dispatch`, `_handle_installation`, `handle_webhook`, and `_org_for_installation`.

Implemented fixes:

- `_upsert_repository` validates that GitHub sends both a repository `id` and `full_name`, preventing malformed rows/null identifiers.
- First sync now links a manually registered repository with the same `(organization_id, full_name)` instead of failing the unique constraint; ownership metadata is normalized to lowercase.
- `default_branch`, `html_url`, `clone_url`, description, privacy, and archived flags are mapped with fallbacks so existing metadata is not wiped.
- Archived repositories always get `scan_enabled=false`. Newly created, previously disconnected, or previously archived repositories are re-enabled on sync. Existing active repositories keep their manually configured `scan_enabled` value, so a sync no longer silently re-enables scanning.
- `_org_for_installation` prefers an `active`/`suspended` installation row for a GitHub installation ID and only falls back to the newest row when none is active/suspended. A revoked historical row can no longer shadow the current organization owner.
- `discover` and `sync_repositories` reject non-active installations (`suspended`/`revoked`) with HTTP 409 and a clear reason.
- `discover` filters malformed GitHub entries before computing `total`, so `total` matches the returned list.
- `sync_repositories` only upserts entries with an ID and full name, applies requested ID filtering correctly (including an explicit selection), and updates `installation.last_synced_at` plus an audit record.
- Webhook dispatch no longer overwrites an intentional `IGNORED` webhook status with `PROCESSED`.
- `installation_repositories.removed` marks repositories `disconnected` and `scan_enabled=false` but never deletes rows, preserving scans, findings, pull requests, and audits; it records a `github.repository_removed` repository event.
- `installation_repositories.added` upserts repositories when GitHub credentials are configured, records `github.repository_added`, and updates `last_synced_at` when anything changed. With missing credentials, removals still apply, additions are skipped, and the event stays `processed` with an explanatory `webhook_events.error` note.

Tests added in `backend/tests/test_github_repository_sync.py` (11 tests): discovery mapping/filtering/error wrapping, sync upsert mapping and idempotency, manual repository linking and `scan_enabled` preservation, archived/disconnected transitions, organization isolation and inactive installation rejection, active-vs-revoked installation mapping preference, `installation_repositories` added/removed retention and events, credential-less webhook additions, installation webhook `created`/missing/deleted behavior, and discovery/sync route mapping.

## Task 2 — Push event and scan queue

Inspected `GithubService._on_push`, `scan_queue.enqueue_scan`, `Settings.sandbox_available`, and code capability reporting.

Implemented fixes:

- `_on_push` now calls `enqueue_scan(..., allow_blocked=True)`. Webhook acknowledgement (`processed`) is separate from scan execution state (`queued`, `blocked`, or reused active job). No path marks a scan successful; only a worker can move a job to `succeeded`.
- When the sandbox is available, a registered push creates/reuses a `queued` job and records `scan.queued` (or `scan.deduplicated` when an active job is reused).
- When the sandbox is unavailable, a registered push creates a `blocked` job with `blocked_reason="sandbox_not_configured"`, records a `scan.blocked` repository event, and returns a message clarifying that no scan was executed.
- Unregistered, inactive/disconnected, `scan_enabled=false`, unknown-installation, and non-branch push deliveries remain `ignored` with a reason and create no job.
- `Settings.sandbox_available` now requires execution enablement **and** `SANDBOX_RUNNER_URL` **and** `SANDBOX_RUNNER_TOKEN`; a URL without a bearer token is not considered an available runner because the runner rejects unauthenticated requests.
- Capability reporting distinguishes missing enablement, missing URL, and missing token.
- Repository lookup normalizes `full_name` (trim/lowercase) to match stored names.

Tests added in `backend/tests/test_github_push_events.py` (11 parameterized cases from 7 test functions): registered push queued acknowledgement separation, duplicate job reuse and audit, unregistered repository, unknown installation, inactive/disabled/disconnected repository cases, non-branch ref, and unavailable-runner cases (disabled execution, missing URL, missing token) producing blocked jobs and audit events without success claims.

## Task 3 — Pull-request retry logic

Inspected `code_finding_service.request_pull_request`, `GithubService.open_pull_request`, and `GithubAppClient`.

Implemented fixes:

- A `blocked` or `failed` `PullRequestRecord` is now retried **in place** instead of returning HTTP 409 forever. Branch/title/body are refreshed, stale GitHub identifiers/timestamps are cleared, and the same record ID/audit lineage is preserved.
- Terminal states (`open`, `merged`, `closed`, and other non-retryable states) still return HTTP 409 with status and record ID, and are never duplicated or reopened.
- Patch approval rows and reviewer rules are immutable and untouched by retries; self-approval and second-reviewer rules remain enforced by the existing approval flow.
- Preconditions are re-evaluated on each retry: missing GitHub App configuration/installation leaves the record `blocked` with `github_not_configured`; `head_branch_ready=false` leaves it `blocked` with `fix_branch_not_pushed`.
- Added `GithubAppClient.branch_exists` calling `GET /repos/{owner}/{repo}/branches/{url-encoded-branch}` with an installation token. HTTP 404/409 mean the branch is absent; other API errors propagate.
- `GithubService.open_pull_request(..., verify_branch=True)` now verifies the head branch on GitHub before creating a PR. `head_branch_ready=true` is treated only as a client assertion.
- Missing branch (`GithubBranchNotFound`) returns the record to `blocked` with `fix_branch_not_pushed` and a retryable message. Branch-verification API errors leave the record `failed` and retryable. PR-creation failures mark `failed` and raise.
- Successful creation sets `open`, clears blocked/error fields, stores GitHub number/URL/API URL/node ID, and records finding, repository, and audit events.

Tests added in `backend/tests/test_github_pull_requests.py` (7 test cases): blocked → branch ready → PR opened in place with approval preservation, retry after missing configuration, failed creation retry in place, branch verification API error retry, terminal merged/closed conflict handling, and branch-name encoding plus 404/409 handling with a fake GitHub client. No real PR was created.

## Task 4 — Patch-to-branch handoff

Inspected remediation/patch service, schemas, capabilities, and `CodePatchDetailPage.tsx`.

Implemented clarifications:

- `schemas/code_intelligence.py`, `code_capabilities.py`, and the UI now clearly distinguish five stages: **recommended patch** (caller-supplied unified diff, not auto-generated), **validated patch** (static checks only without sandbox; validation is `partial`, not a fabricated pass), **approved patch** (immutable reviewer decision), **pushed branch** (external engineer/CI action), and **opened PR** (server verifies the branch exists).
- `head_branch_ready` is documented in schema and UI as a client assertion that an external actor pushed the branch; it is not proof of branch existence, and the server verifies against GitHub before creating a PR.
- `CodePatchDetailPage.tsx` now shows a **Remediation handoff** card covering the five stages, truthful copy that AgentOps does not generate diffs, apply patches, commit, or push branches, and a `Retry pull request` label for blocked/failed PR records.
- No automatic patch generation or branch push was invented; these remain explicit limitations documented in `docs/GITHUB_INTEGRATION_VERIFICATION.md` and `docs/PRODUCTION_READINESS_GAPS.md`.

## Task 5 — Live AI investigation readiness

Inspected Gemini provider, `LLMClient`, code-finding investigation flow, and LangGraph orchestrator.

Implemented fixes:

- `code_finding_service` live investigations now go through `LLMClient.structured_messages` instead of constructing provider calls directly, so provider selection, timeout, retry, and `LLMUsageRecord` token/cost/latency/error accounting apply to code investigations as well. Provider failures mark the investigation `failed`, record an `investigation.failed` repository event, commit, and raise a conflict with provider/reason details.
- `LLMClient.structured_messages` returns `(parsed, response)` and shares usage/cost recording with incident agents.
- Fixed `Orchestrator._refresh_usage`: `AgentStep.tokens_used` is now summed from usage records scoped to that `agent_step_id` instead of copying cumulative run tokens, which inflated per-step/per-agent analytics.
- Verified Gemini provider behavior: fixed REST endpoint, key sent only in `x-goog-api-key` header, configured timeout, bounded retries on 429/5xx, immediate `LLMConfigurationError` on non-retryable 4xx.

Tests added in `backend/tests/test_ai_workflow_integration.py` (3 mocked integration tests using a synthetic local fixture, no network, no real key):

1. Full pause/resume flow through four Gemini agents, approval pause, resume, completed run; asserts step tokens/cost, run totals, six usage records, audit usage endpoints, timeout forwarding, header-only key, and key absence from responses/checkpoint/errors.
2. Timeout/retry degradation: repeated `httpx.ReadTimeout` yields deterministic degraded steps, failure usage rows, `agent_degraded` timeline events, then successful resume for verification/reporting.
3. Configuration error: 401 is not retried, `LLMConfigurationError` propagates, run/step/usage failure persists with redacted errors, and the fake key never appears in persisted or returned data.

**Not claimed:** live production Gemini investigation was not executed. Only mocked offline integration is verified.

## Task 6 — Frontend integration

Inspected `CodeGithubPage.tsx` and `api.ts`.

Bug fixes in `CodeGithubPage.tsx`:

- `sync.error` was only rendered inside the Discover modal, so a failed **Sync all** from an installation card was invisible. The page now shows the sync error when the Discover modal is closed.
- Failed sync/disconnect mutation errors persisted across closing/reopening dialogs. Open/close helpers now reset the relevant mutation state when no request is in flight.
- Discover modal Cancel/header/Escape now share one close path that also clears the selected repository set and stale mutation errors. Switching between installations resets selection and stale sync errors.
- Loading, error, empty, unconfigured/configured, installation metadata, callback badge, and disabled-action behavior were preserved and locked with tests.

Tests added:

- `frontend/src/test/codeGithubPage.test.tsx` (15 tests): loading state, status error with no fabricated config, unconfigured missing settings, configured status + install link + multiple installations/metadata, configured empty state, register installation success with invalidation, register failure retaining input, discover loading/data/selection toggle/sync selected/banner/dismiss, discover empty state, discover error and cancel, Sync all error surfaced and cleared on reopen, failed modal sync/selection reset on reopen, disconnect confirm/cancel/error/stale-error reset/success refresh, and install callback success/failure banners with query stripping.
- `frontend/src/test/api.test.ts`: added one contract test asserting exact verbs/paths/bodies for all `api.code.github` endpoints (`status`, `installations`, `connect`, `disconnect`, `discover`, `sync` selected, `sync` all).

**Limitation:** tests use a mocked API in jsdom; no live browser E2E against GitHub was performed.

## Task 7 — Documentation

- `docs/GITHUB_INTEGRATION_VERIFICATION.md` — rewritten with Phase 2 verification tables, behaviors, test coverage, production installation `193141957` gap, validation results, categorized status, and manual actions.
- `docs/PHASE_2_IMPLEMENTATION_REPORT.md` — this report.
- `docs/PRODUCTION_READINESS_GAPS.md` — remaining deployment blockers and prioritized gaps.

## Task 8 — Final validation

### Backend tests

Command from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
```

Result: **309 passed, 1 skipped, 518 warnings in 86.81s (0:01:26)**. Baseline was 277 passed plus 32 new backend test cases (11 repository sync, 11 push event cases, 7 pull request cases, 3 AI workflow integration).

### Ruff

```powershell
.\.venv\Scripts\python.exe -m ruff check app tests migrations/versions/c4d9e7a21f05_add_created_at_indexes.py
```

Result: **All checks passed!** The new migration was also formatted with `ruff format`.

### Frontend tests

Command from `frontend/`: `npm test`  
Result: **6 test files passed, 36 tests passed** (`api.test.ts` 5, `codeComponents.test.tsx` 7, `codeGithubPage.test.tsx` 15, `codeScanDetail.test.tsx` 4, `incidentActionsRBAC.test.tsx` 2, `primaryNavigation.test.tsx` 3).

### Frontend production build

Command from `frontend/`: `npm run build`  
Result: **passed** — `tsc -b && vite build`, Vite 5.4.21, 2256 modules transformed, output in `frontend/dist`.

### Alembic migration checks

- `alembic check` on a fresh temporary SQLite database exposed three indexes declared by `TimestampMixin` (`created_at ... index=True`) that were missing from the prior head: `ix_github_install_states_created_at`, `ix_organization_invites_created_at`, `ix_code_artifacts_created_at`.
- Added `backend/migrations/versions/c4d9e7a21f05_add_created_at_indexes.py` with `down_revision = "a3f8c1d92e47"`; it adds the three indexes with `op.batch_alter_table` and drops them in downgrade.
- Verified on a temporary fresh SQLite database (not production data): `alembic upgrade head` (exit 0, all 5 revisions), `alembic current` → `c4d9e7a21f05 (head)`, `alembic check` → `No new upgrade operations detected.`, `alembic downgrade a3f8c1d92e47`, `alembic upgrade head`, `alembic check` again → all exit 0. Temporary database removed.
- `alembic heads`: single head `c4d9e7a21f05`.
- Offline `alembic upgrade head --sql` fails under SQLite because batch mode needs live reflection for `repositories`; this is a local SQLite tooling limitation, not a migration error. Production PostgreSQL must still be migrated and checked during an approved deployment window.

### Secret scan

- Scanned 23 changed/untracked files (including docs, the new migration/test files, and the two pre-existing staged files) with redacted content patterns: Google API key form, private-key blocks, GitHub/OpenAI/AWS/Slack token forms, JWT literals, hardcoded secret assignments.
- **No real credential pattern matched.** The only three matches were the generic `hardcoded_secret_assignment` pattern on benign placeholders: the pre-existing dev-only insecure default sentinel in `backend/app/core/config.py` line 18 (unchanged by Phase 2) and synthetic test-only webhook secret placeholders in `backend/tests/test_github_push_events.py` and `backend/tests/test_github_repository_sync.py`. No secret values were printed or reused.
- Full source scan only matched pre-existing synthetic test/demo fixtures in `backend/app/scanners/demo_fixtures.py`, `backend/tests/test_finding_redaction.py`, `backend/tests/test_knowledge.py`, `backend/tests/test_llm_providers.py`, and `backend/tests/test_logs.py`. None were modified in Phase 2.

### Git checks

- `git diff --check`: exit 0 (no whitespace errors).
- `git status --short`: Phase 2 edits are uncommitted/untracked; pre-existing staged `README.md` and `docs/RENDER_DEPLOYMENT.md` were left untouched.

## Changed files

Modified:

- `backend/app/agents/orchestrator.py`
- `backend/app/core/config.py`
- `backend/app/llm/client.py`
- `backend/app/schemas/code_intelligence.py`
- `backend/app/services/code_capabilities.py`
- `backend/app/services/code_finding_service.py`
- `backend/app/services/github_service.py`
- `backend/app/services/scan_queue.py`
- `frontend/src/pages/CodeGithubPage.tsx`
- `frontend/src/pages/CodePatchDetailPage.tsx`
- `frontend/src/test/api.test.ts`
- `docs/GITHUB_INTEGRATION_VERIFICATION.md` (new file in this phase, rewritten from the pre-Phase-2 document)

Added:

- `backend/migrations/versions/c4d9e7a21f05_add_created_at_indexes.py`
- `backend/tests/github_test_utils.py`
- `backend/tests/test_github_repository_sync.py`
- `backend/tests/test_github_push_events.py`
- `backend/tests/test_github_pull_requests.py`
- `backend/tests/test_ai_workflow_integration.py`
- `frontend/src/test/codeGithubPage.test.tsx`
- `docs/PHASE_2_IMPLEMENTATION_REPORT.md`
- `docs/PRODUCTION_READINESS_GAPS.md`

Not modified by Phase 2 (pre-existing staged changes): `README.md`, `docs/RENDER_DEPLOYMENT.md`.

## Summary of bugs fixed

1. Webhook `ignored` status was overwritten to `processed` after dispatch.
2. Removing repositories via `installation_repositories` lacked repository event/audit clarity for disconnected history (rows retained now with event).
3. Discovery `total` counted malformed entries that were omitted from the list.
4. Inactive/suspended/revoked installations could still be discovered/synced.
5. Manual repository with the same `full_name` could collide with GitHub upsert instead of being linked.
6. Sync re-enabled scanning on existing active repositories and did not re-enable disconnected/archived repositories correctly.
7. A revoked installation row could shadow the active organization mapping for the same installation ID.
8. Push with unavailable sandbox was ignored instead of recording a retryable blocked job with audit, and acknowledged state could be confused with execution; URL without runner token was treated as an available sandbox.
9. Blocked/failed PR records permanently blocked legitimate retries.
10. `head_branch_ready=true` was trusted without verifying branch existence on GitHub.
11. Code-finding live LLM calls bypassed usage/cost accounting.
12. Per-step `AgentStep.tokens_used` copied cumulative run tokens, inflating analytics.
13. Frontend Sync all errors were invisible when the Discover modal was closed; stale sync/disconnect errors and selection persisted across dialog reopen; Cancel did not clear selection.
14. Patch detail UI did not clearly distinguish handoff stages or explain that AgentOps does not generate diffs/apply/push branches.
15. Alembic model/migration drift: three `created_at` indexes declared by `TimestampMixin` were missing from the migration chain.

## Remaining deployment blockers

See `docs/PRODUCTION_READINESS_GAPS.md` for the full prioritized list. Principal blockers: no deployed background worker, no sandbox runner infrastructure, no private-repo clone auth design, production installation mapping unverified, new migration not applied to production, live Gemini/PR flows not executed, automated patch generation/branch push not implemented, artifact storage disabled in Render blueprint, and no browser E2E against live GitHub.

## Manual actions required

1. Review and apply migration `c4d9e7a21f05` during an approved deployment (back up and verify on PostgreSQL; tested locally only on SQLite).
2. Provide an authorized production admin session or read-only database query to verify installation `193141957`, its owning organization, status, and repository rows.
3. Inspect Render dashboard for `SANDBOX_EXECUTION_ENABLED`, `SANDBOX_RUNNER_URL`, `SANDBOX_RUNNER_TOKEN`, `CODE_ARTIFACT_DIR`, and any separately deployed worker; reconcile with checked-in `render.yaml`.
4. Confirm GitHub App subscriptions (`installation`, `installation_repositories`, `push`, `pull_request`), permissions, and repository access.
5. Decide whether to provision an isolated sandbox runner and worker service and design private-repository clone authentication.
6. If live verification is desired, explicitly approve a staging/test-repo PR flow and a budget/timeout-controlled live Gemini smoke test.
7. Review and commit/push Phase 2 changes when ready (nothing was committed or pushed).

## Recommended next phase

Phase 3 — Controlled Sandbox and Worker Deployment Readiness: containerized/fail-closed sandbox runner contract hardening, private repository clone authentication design, worker deployment blueprint (without enabling execution by default), staging GitHub App installation verification, application of pending migrations in a controlled environment, and a supervised end-to-end staging workflow from webhook to PR against a disposable test repository. Live AI/PR verification should be opt-in and budget/rate-limited.
