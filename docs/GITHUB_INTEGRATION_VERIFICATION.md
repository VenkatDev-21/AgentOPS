# GitHub Integration Verification (Phase 2)

**Date:** 2026-12-15  
**Baseline audit:** `5088c1b` (`fix: harden GitHub webhook verification and add audit docs`)  
**Phase 2 code state:** working tree changes on top of `5088c1b` — **uncommitted, not pushed, not deployed**  
**Production API:** `https://agentops-intelligence-api.onrender.com`  
**Scope:** GitHub App installation/repository mapping, repository sync, push/scan queueing, worker/sandbox availability, AI investigation, human approval, pull-request creation, patch-to-branch handoff, and frontend GitHub connection UI.

> This document supersedes the pre-Phase-2 verification dated 2026-12-15. Phase 2 was performed offline against source code, local tests, and temporary local databases. No production data was modified, no production scan was triggered, no sandbox execution was enabled, no untrusted repository code was executed, no production credential was printed, and no production pull request was created.

## 1. Verification summary

| Area | Phase 2 status | Evidence |
| --- | --- | --- |
| Webhook signature, ping, delivery dedupe, `ignored` status preservation | Verified by tests; production result reported earlier by user | `github_service.py`, `test_github_repository_sync.py`, existing webhook tests; reported production `processed`/`duplicate` and HTTP 401 invalid signature |
| Installation/repository mapping and synchronization | Implemented and covered by new unit/route tests; production state still unverified | `discover`, `sync_repositories`, `_upsert_repository`, webhook `installation`/`installation_repositories` tests |
| Push event handling and scan queue separation | Implemented and covered by new tests; production worker/sandbox still absent | `_on_push`, `enqueue_scan`, `test_github_push_events.py` |
| Pull-request retry and real branch verification | Implemented and covered by tests with a fake GitHub client; no real PR created | `request_pull_request`, `open_pull_request`, `branch_exists`, `test_github_pull_requests.py` |
| Patch-to-branch handoff | Clarified truthfully in API copy, UI, and docs; branch pushing is still manual/external | `code_finding_service.py`, `code_intelligence.py`, `CodePatchDetailPage.tsx` |
| AI provider / LangGraph integration | Offline mocked integration tests passed; live production Gemini investigation not executed | `gemini.py`, `llm/client.py`, `orchestrator.py`, `test_ai_workflow_integration.py` |
| Frontend GitHub connection page | Covered by 15 new page tests and 1 new API contract test; production build passed | `CodeGithubPage.tsx`, `codeGithubPage.test.tsx`, `api.test.ts` |
| Background worker | Local implementation exists; not declared in the Render blueprint | `backend/app/worker/scan_worker.py`, `docker-compose.yml`, `render.yaml` |
| Sandbox runner | Fail-closed HTTP client exists; no runner service/host in repository or deployed | `SandboxExecutor`, `docs/SANDBOX_SECURITY.md` |
| Backend test suite | Passed: **309 passed, 1 skipped, 518 warnings in 86.81s** | Full `pytest` run from `backend/` on 2026-12-15 |
| Backend lint | Passed: **All checks passed!** | `ruff check app tests` |
| Frontend test suite | Passed: **6 files, 36 tests** | `npm test` from `frontend/` on 2026-12-15 |
| Frontend production build | Passed: `tsc -b && vite build`, 2256 modules | `npm run build` from `frontend/` on 2026-12-15 |
| Alembic migration chain | Single head `c4d9e7a21f05`; fresh temp SQLite upgrade/current/check/downgrade/upgrade/check passed | Temporary database check on 2026-12-15 |
| Secret scan | Changed/untracked scan only matched benign placeholders (pre-existing dev sentinel constant and synthetic test-only webhook secret placeholder); full-repo scan only matched pre-existing synthetic test/demo fixtures | Redacted pattern scan; no secret values printed |

## 2. GitHub App installation and repository synchronization

### 2.1 Storage and organization mapping

- `GithubInstallation` stores GitHub's numeric installation ID and is unique per `(organization_id, installation_id)`. Records are retained for audit; `status` is `active`, `suspended`, or `revoked`.
- `Repository` is organization-scoped and maps to GitHub through `organization_id`, internal `installation_id` FK to `github_installations.id`, and `github_repo_id`.
- `connect_installation` verifies the installation with GitHub before storing it and blocks another organization from claiming an active/suspended installation. The callback uses signed, single-use, expiring state.
- `discover` returns live GitHub metadata only and does not persist local rows. It now rejects inactive installations and filters out malformed entries, so `total` equals the returned repository list length.
- `sync_repositories` rejects inactive installations, filters requested repository IDs, upserts selected repositories, updates `installation.last_synced_at`, and writes an audit event.
- `_upsert_repository` now:
  - validates `id` and `full_name`;
  - links an existing manually registered repository with the same `(organization_id, full_name)` instead of violating the unique constraint;
  - preserves source metadata with fallbacks for existing `html_url`/`clone_url`;
  - sets `scan_enabled=false` for archived repositories;
  - re-enables scanning only for new, previously disconnected, or previously archived repositories, preserving a manual `scan_enabled=false` choice on active repositories;
  - keeps the internal `installation_id` and GitHub `github_repo_id` aligned.
- `_org_for_installation` now prefers an active/suspended installation row for the numeric installation ID, falling back to the newest row only when none is active/suspended. A revoked historical row cannot shadow the current organization owner.

### 2.2 Webhook behavior that affects mapping

`handle_webhook` records every delivery and applies the dispatch result without overwriting an intentional `ignored` status:

- `ping` → `processed`; no database mutation beyond the webhook event row.
- Duplicate `X-GitHub-Delivery` → returns `status: duplicate`.
- `installation`:
  - Unknown organization/installation or missing local row → `ignored` with an explanatory note.
  - `deleted`/`suspend` → installation becomes `revoked`/`suspended`, its repositories are marked `disconnected` with `scan_enabled=false`.
  - `unsuspend` → installation becomes `active`.
  - Other actions, including `created`, perform no mutation beyond the recorded event.
- `installation_repositories`:
  - Removed repositories are marked `disconnected` and `scan_enabled=false`; rows are **never deleted**, so historical scans, findings, pull requests, and audit records remain attached. A `github.repository_removed` repository event is recorded.
  - Added repositories are upserted from the webhook payload when GitHub credentials are configured; a `github.repository_added` event is recorded.
  - When credentials are missing, removals are still applied, additions are not synchronized, and the event remains `processed` with an explanatory note in `webhook_events.error`.
  - `installation.last_synced_at` is updated when any repository change is applied.

### 2.3 Tests added for Task 1

`backend/tests/test_github_repository_sync.py` (11 tests) covers:

- discovery metadata mapping without persistence, malformed-entry filtering, and GitHub API error wrapping;
- sync mapping of internal `installation_id`, `github_repo_id`, default branch, metadata, `last_synced_at`, and idempotent upsert;
- selection sync preserving manual `scan_enabled=false` and linking a manually registered repository by name;
- reconnecting disconnected repositories and archived repository behavior;
- organization isolation and rejection of inactive installations;
- active/suspended preference over a newer revoked installation mapping;
- `installation_repositories` added/removed behavior retaining historical rows and writing repository events;
- webhook additions without credentials;
- `installation` webhook `created`/missing/deleted behavior and audit retention;
- discovery/sync route mapping to the service layer.

### 2.4 Production verification of installation `193141957`

The original audit could not independently read production installation/repository rows:

- `GET /api/v1/code/github/status` without authentication returned **HTTP 401**.
- `GET /api/v1/code/capabilities` without authentication returned **HTTP 401**.
- No accepted production admin bearer token or production database session was available, and credentials were not guessed.
- Those requests were **not re-run** during Phase 2. The reported webhook results (`install`/`installation.created` and `installation_repositories.added` returning `processed`, duplicate redelivery returning `duplicate`, invalid signature returning 401) remain user-reported evidence, not fresh independent verification.

**Conclusion:** the application code and new tests cover organization-scoped mapping and webhook handling, but production installation `193141957`, its owner, current status, and installed repository rows remain **unverified pending an authorized admin API or read-only DB check**.

## 3. Push event handling and scan queue

`_on_push` and `enqueue_scan` now separate webhook acknowledgement from scan execution state:

| Scenario | Webhook status | Scan job | Audit behavior |
| --- | --- | --- | --- |
| Registered, active, `scan_enabled=true` push, sandbox available | `processed` (acknowledgement only) | `queued` | `scan.queued` repository event; message states no scan has run yet |
| Registered push, unavailable sandbox | `processed` (acknowledgement only) | `blocked`, `blocked_reason="sandbox_not_configured"`, finished timestamp set | `scan.blocked` repository event; message states no scan was executed |
| Duplicate push while active job exists in five-minute window | `processed` | Existing `queued`/`running` job reused | `scan.deduplicated` repository event |
| Unregistered repository, unknown installation, inactive/disconnected repository, `scan_enabled=false`, or non-branch ref | `ignored` with reason | No scan job | None |

Additional behavior:

- `enqueue_scan(..., allow_blocked=True)` never reports success; only a worker can move a job to `succeeded`.
- An unavailable sandbox is now defined by `settings.sandbox_available`, which requires **all three**: `SANDBOX_EXECUTION_ENABLED=true`, `SANDBOX_RUNNER_URL`, and `SANDBOX_RUNNER_TOKEN`. A URL without a token is not treated as available.
- Capability reporting distinguishes missing execution enablement, missing runner URL, and missing runner token.
- A queued job still requires a separate worker to claim it and an external sandbox runner to execute it.

`backend/tests/test_github_push_events.py` (11 parameterized test cases) covers: registered push acknowledgement + queued job separation, duplicate reuse and audit, unregistered repository, unknown installation, inactive/disabled/disconnected repository cases, non-branch ref, and unavailable-runner cases (execution disabled, URL missing, token missing) creating blocked jobs with audit records and no success claims.

**Production note:** the previously reported production `push` returning `processed` is consistent with a queued, blocked, or deduplicated job under this code, and is **not proof that a scan executed or produced findings**. The checked-in `render.yaml` still declares no worker and no sandbox settings; Render dashboard configuration must be reconciled separately.

## 4. Worker and sandbox runner availability

No worker or sandbox deployment work was performed in Phase 2, and sandbox execution remains disabled.

- Local worker: `backend/app/worker/scan_worker.py` polls `scan_jobs`, claims work with leases, executes through `executor_for(mode)`, and records blocked/failed/succeeded states honestly.
- Local compose: `docker-compose.yml` defines a `worker` service with sandbox execution disabled by default and no sandbox runner service.
- Render blueprint: `render.yaml` defines only PostgreSQL and the web API; no background worker, no sandbox environment variables, and `CODE_ARTIFACT_DIR=""` (artifact storage disabled).
- Sandbox implementation: `SandboxExecutor` is an HTTP client for `POST /v1/scan` against `SANDBOX_RUNNER_URL` with bearer token. No runner implementation or host exists in this repository.
- Fail-closed gates: execution disabled, missing runner URL, missing runner token, missing clone URL, missing scanners, unreachable runner, non-2xx response, or invalid response all become explicit blocked/unavailable outcomes; no findings are fabricated.
- Private repository clone authentication remains an open design gap: the dispatch payload carries `clone_url` but no credential path is defined for the runner.
- No repository code was executed, and no fake worker or fake sandbox was added.

## 5. Live AI investigation readiness

### 5.1 Gemini provider and LangGraph workflow

- `GeminiProvider` calls the fixed Gemini REST endpoint through `httpx.post`, sends the API key in the `x-goog-api-key` header (not in the URL), enforces configured timeout, retries 429/5xx transient failures with bounded retries, and raises `LLMConfigurationError` immediately for non-retryable 4xx responses.
- `LLMClient.structured_messages` records every provider call in `llm_usage_records` with provider, model, prompt/completion tokens, estimated cost, latency, success flag, and redacted error text. It is now used by both incident agents and code-finding investigations, so code-finding live LLM calls are tracked instead of bypassing usage accounting.
- The incident orchestrator pauses at the human approval gate, persists a checkpoint, and resumes pending work after approval. Runtime `LLMError` degrades a step to deterministic fallback output with `llm_degraded` and an `agent_degraded` timeline event; configuration errors fail loudly and persist the failed run/step/usage record.
- Fixed per-step token accounting in `Orchestrator._refresh_usage`: `AgentStep.tokens_used` is now summed from usage records scoped to that `agent_step_id` instead of copying cumulative run tokens, which previously inflated multi-step/per-agent analytics sums.

### 5.2 Offline integration tests

`backend/tests/test_ai_workflow_integration.py` (3 tests) uses a mocked Gemini HTTP layer and a synthetic local fixture (no network calls, no production incident, no real credential):

1. Full pause/resume flow: four agents run through Gemini, run pauses at approval, approve-all resumes verification/reporting, final run completes; asserts per-step tokens/cost, run totals, six usage records, audit usage endpoints, timeout passed on every request, key only in header, and key absent from responses/checkpoint/error data.
2. Timeout/retry degradation: repeated `httpx.ReadTimeout` on the four paused steps produces deterministic degraded steps, failure usage rows, `agent_degraded` timeline events, then resume succeeds for verification/reporting with mixed usage and cost.
3. Configuration error: 401 response is not retried, `LLMConfigurationError` propagates, the run/step/usage failure is persisted with redacted error text, and the fake key never appears in persisted or returned data.

**Limitation:** live production Gemini behavior (real key quota, model availability, latency, cost, and a real investigation on an existing safe finding) has **not** been executed. No production incident was created and no live-investigation success is claimed.

## 6. Pull-request retry and branch verification

### 6.1 Retry state transition

`request_pull_request` previously raised HTTP 409 whenever any `PullRequestRecord` existed for a patch, permanently blocking legitimate retries after a blocked or failed attempt. Now:

- `open`, `merged`, `closed`, and other terminal/non-retryable records still return HTTP 409 with status and record ID details and are never duplicated or reopened.
- A `blocked` or `failed` record is retried **in place** (same record ID/audit lineage): branch/title/body are refreshed from the request, stale GitHub identifiers/timestamps are cleared, and the record moves to `blocked` while preconditions are checked.
- Patch approval decisions and reviewer rules remain immutable; the approved patch and approval rows are never modified by retry.
- Blocked reasons include `github_not_configured` and `fix_branch_not_pushed`; retries after prerequisites are satisfied can transition `blocked → open`.
- Missing-branch verification (`GithubBranchNotFound`) leaves/returns the record as `blocked` with `blocked_reason="fix_branch_not_pushed"` and a retryable message.
- A GitHub branch-verification API error marks the record `failed` (retryable) and surfaces a failure; PR creation API errors mark `failed` and raise.
- Successful creation sets status `open`, clears blocked/error fields, stores GitHub number/URL/API URL/node ID, and records finding, repository, and audit events.

### 6.2 Real branch verification

- `GithubAppClient.branch_exists` calls `GET /repos/{owner}/{repo}/branches/{url-encoded-branch}` with an installation token. 404/409 mean the branch is absent; other GitHub API errors propagate.
- `GithubService.open_pull_request` verifies branch existence by default (`verify_branch=True`) before calling `POST /repos/{owner}/{repo}/pulls`; `head_branch_ready=true` is only a client preflight assertion, not proof of branch existence.
- `backend/tests/test_github_pull_requests.py` (7 test cases) covers blocked → branch ready → PR opened in place preserving approval rows, retry after missing configuration, failed creation retry in place, branch verification API error retry, terminal `closed`/`merged` conflict cases, and branch-name URL encoding/404/409 handling with a fake GitHub client.

**No real production pull request was created during Phase 2.**

## 7. Patch-to-branch handoff

AgentOps distinguishes these stages; one does not imply the next:

| Stage | What it means | What AgentOps actually does |
| --- | --- | --- |
| Recommended patch | Caller-supplied unified diff stored for review | `create_patch` stores the diff; it does **not** generate diffs from investigations automatically |
| Validated patch | Static checks recorded; without a sandbox tests are not executed and validation is `partial`, not a fabricated pass | Validation result is stored; no repository code execution without sandbox |
| Approved patch | Reviewer decision recorded; approvals are immutable and self-approval is blocked | Approval stored; does not modify or apply the diff |
| Pushed branch | Branch exists on GitHub after an external engineer/CI push | AgentOps does **not** apply patches, commit, or push branches; server verifies branch existence only when a PR is requested |
| Opened pull request | Real PR was created on GitHub after approval + configured installation + branch verification | PR record stores GitHub identifiers; tested with fake client, not live-verified |

`head_branch_ready` is explicitly documented in API schema and UI as an assertion that an external actor pushed the branch; it is not treated as proof. `CodePatchDetailPage.tsx` now shows a **Remediation handoff** card with the five stages, truthful copy about diff generation/application/push limitations, and `Retry pull request` labeling for blocked/failed PR records.
No successful remediation is invented when patch generation, branch pushing, or sandbox validation has not occurred.

## 8. Frontend integration

`CodeGithubPage.tsx` fixes:

- **Sync all errors were invisible:** `sync.error` was only rendered inside the Discover modal, so clicking **Sync all** on an installation card and failing showed nothing. The page now surfaces `sync.error` when the Discover modal is closed.
- **Stale mutation errors persisted:** failed sync errors stayed visible after closing/reopening the Discover dialog for another action/installation, and failed disconnect errors persisted across modal reopen. Discover/disconnect open/close helpers now reset the corresponding mutation state when no request is in flight.
- **Cancel did not clear selection:** Discover modal Cancel/header/Escape now share one close path that clears the selected repository set as well as the target installation.
- Existing loading, error, empty, unconfigured/configured, installation metadata, callback badge, and disabled-action behavior was preserved and locked with tests.

Tests added:

- `frontend/src/test/codeGithubPage.test.tsx` (15 tests): loading state; status error with no fabricated config; unconfigured missing settings + empty state; configured status + install link + multiple installations/metadata; configured empty state; connect register success with invalidation; connect error; discover loading/data/filtered selection/sync success + dismiss; discover empty state; discover error; Sync all error surfaced and cleared on reopen; failed modal sync/selection cleared on reopen; disconnect confirm/cancel/error/stale-error reset/success refresh; install callback success and failure banners with query stripping.
- `frontend/src/test/api.test.ts`: added one contract test asserting exact verbs/paths/bodies for `api.code.github` status, installations, connect, disconnect, discover, sync selected, and sync all.

**Limitation:** frontend tests use a mocked API in jsdom. No browser E2E against live GitHub was performed.

## 9. Missing pieces for a genuine end-to-end workflow

The intended chain is:

`GitHub webhook → repository sync → scan execution → finding → AI investigation → patch/approval → branch push → PR creation`

Remaining gaps after Phase 2:

1. **Fresh production mapping evidence:** authorized confirmation that installation `193141957` is active, owned by the expected organization, and has expected repository rows and mappings.
2. **Production worker:** Render blueprint has no worker; queued webhook/manual scan jobs are not drained by the deployed blueprint.
3. **Sandbox runner infrastructure:** no runner service/host is provided; no real repository scanning executes.
4. **Private repository clone authentication:** runner contract has no credential path for private GitHub clones while keeping credentials out of untrusted containers.
5. **Render/push configuration reconciliation:** confirm whether production has sandbox variables/worker and verify GitHub App subscriptions/permissions; a `processed` push no longer proves execution.
6. **Automated remediation-to-branch bridge:** AgentOps still does not generate/apply approved diffs or push fix branches; branch readiness remains an external manual/CI handoff.
7. **Live AI and live PR proof:** offline mocked workflows pass; live production Gemini investigation and live GitHub PR creation remain unexecuted/manual.
8. **Production migration application:** new migration `c4d9e7a21f05` must be applied to the production database during an approved deployment window.
9. **Browser/live UI verification:** frontend tests are mocked; a live browser walkthrough against a non-production GitHub App installation remains future work.
10. **Artifact storage in production:** disabled by `CODE_ARTIFACT_DIR=""` in the checked-in Render blueprint.

Closed from the original audit's gaps: repository sync/upsert/installation-webhook test coverage, push queue/no-runner behavior and blocked audit, PR retry dead end, real branch-existence verification, token/cost accounting for code investigations, per-step token inflation, frontend `CodeGithubPage` coverage, and Alembic model/migration drift for missing `created_at` indexes.

## 10. Test and production check results

### Backend

- Command (from `backend/`): `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider`
- Result: **309 passed, 1 skipped, 518 warnings in 86.81s (0:01:26)**
- Command: `.\.venv\Scripts\python.exe -m ruff check app tests`
- Result: **All checks passed!**

New backend test files in the full run:

- `test_github_repository_sync.py`: 11 passed
- `test_github_push_events.py`: 11 passed (parameterized cases from 7 test functions)
- `test_github_pull_requests.py`: 7 passed
- `test_ai_workflow_integration.py`: 3 passed
- Supporting helper: `backend/tests/github_test_utils.py`

### Frontend

- Command (from `frontend/`): `npm test`
- Result: **6 test files passed, 36 tests passed**
  - `api.test.ts` (5 tests, including new GitHub endpoint contract test)
  - `codeComponents.test.tsx` (7)
  - `codeGithubPage.test.tsx` (15)
  - `codeScanDetail.test.tsx` (4)
  - `incidentActionsRBAC.test.tsx` (2)
  - `primaryNavigation.test.tsx` (3)
- Command: `npm run build`
- Result: **passed** — `tsc -b && vite build`, Vite 5.4.21, 2256 modules transformed, output in `frontend/dist`.

### Alembic

- `alembic heads`: single head **`c4d9e7a21f05`**.
- New migration `c4d9e7a21f05_add_created_at_indexes.py` adds the three indexes declared by `TimestampMixin` but missing from the prior head (`ix_github_install_states_created_at`, `ix_organization_invites_created_at`, `ix_code_artifacts_created_at`).
- Against a temporary fresh SQLite database (not production data):
  - `alembic upgrade head` → exit 0, applied all 5 revisions through `c4d9e7a21f05`.
  - `alembic current` → `c4d9e7a21f05 (head)`.
  - `alembic check` → exit 0, `No new upgrade operations detected.`
  - `alembic downgrade a3f8c1d92e47`, `alembic upgrade head`, `alembic check` again → exit 0, no drift.
- The temporary database files were removed after the check.
- Offline `alembic upgrade head --sql` is not usable with SQLite batch reflection on `repositories` (Alembic requires a live connection to reflect batch tables); this is a local SQLite tooling limitation, and the live temp-database upgrade path above succeeded.

### Secret scan

- Scanned 23 changed/untracked files (including the two pre-existing staged files) with redacted content patterns (Google API key form, private-key blocks, GitHub/OpenAI/AWS/Slack token forms, JWT literals, hardcoded secret assignments).
- **No real credential pattern matched.** The only three matches were the generic `hardcoded_secret_assignment` pattern on benign placeholders: the pre-existing dev-only insecure default sentinel in `backend/app/core/config.py` (line 18, unchanged by Phase 2) and synthetic test-only webhook secret placeholders in `backend/tests/test_github_push_events.py` and `backend/tests/test_github_repository_sync.py`. No secret values were printed or reused.
- Full tracked+untracked source scan (excluding ignored/venv/node_modules/dist/db/artifacts) only matched pre-existing synthetic test/demo fixtures in `backend/app/scanners/demo_fixtures.py`, `backend/tests/test_finding_redaction.py`, `backend/tests/test_knowledge.py`, `backend/tests/test_llm_providers.py`, and `backend/tests/test_logs.py`. None of those files were modified in Phase 2.

### Git checks

- `git diff --check`: exit 0 (no whitespace errors).
- `git status --short`: Phase 2 changes are uncommitted/untracked working-tree edits; pre-existing staged `README.md` and `docs/RENDER_DEPLOYMENT.md` were left untouched.

### Production read-only probes (from the original audit, not re-run in Phase 2)

| Request | Result |
| --- | --- |
| `GET /api/v1/health` | HTTP 200, `status: ok` |
| `GET /api/v1/health/ready` | HTTP 200, environment `production`, database `ok`, LLM provider `gemini` / `gemini-3.8-flash` |
| `GET /api/v1/code/github/status` (unauthenticated) | HTTP 401 |
| `GET /api/v1/code/capabilities` (unauthenticated) | HTTP 401 |

User-reported production webhook evidence (not independently captured in this session): `ping`, `push`, `installation.created`, and `installation_repositories.added` returned HTTP 200 `processed`; push redelivery returned `duplicate`; invalid signature returned HTTP 401.

## 11. Categorized status

### Verified working (code + offline tests)

- Webhook signature verification, ping acknowledgement, delivery deduplication, and `ignored` status preservation.
- Signed one-time installation state, tamper/expiry rejection, cross-organization claim guard.
- Organization-scoped discovery/sync/upsert, installation webhook branches, removed-repository history retention, manual `scan_enabled` preservation, archived/disconnected transitions.
- Push acknowledgment vs scan job state separation; queued/blocked/deduplicated/ignored behavior; blocked audit records; missing runner token treated as unavailable.
- Patch approval controls (second reviewer, no self-approval, partial-validation acknowledgement, immutable approvals) and blocked/failed PR retries.
- Real branch existence verification (mocked GitHub client) and terminal PR state conflict handling.
- Incident workflow pause/resume, timeout degradation, configuration error handling, usage/cost ledger, per-step token accounting, API key non-leakage (mocked Gemini HTTP layer).
- Frontend `CodeGithubPage` status, discovery, sync, disconnect, error, loading, empty, and callback flows with mocked API; frontend production build.
- Backend full test suite, ruff lint, Alembic fresh-database upgrade and check.

### Partially working / not live-verified

- Production GitHub installation mapping and repository rows for `193141957` (requires authorized read).
- Production push handling and Render configuration (reported `processed` needs reconciliation; no worker in blueprint).
- Live Gemini production investigations (offline mocked integration passes; no real provider call executed).
- Live GitHub PR creation (code and fake-client tests pass; no real PR created).
- Patch-to-branch handoff (explicitly manual/external; UI/doc copy clarified).

### Not working / not deployed

- Production background scan worker (not in Render blueprint).
- Sandbox runner service/host and real scanner execution (not present/deployed; execution remains disabled).
- Private repository clone authentication for the runner (not designed/implemented).
- Automated patch generation/apply/commit/branch push.
- Artifact storage in production (`CODE_ARTIFACT_DIR=""`).
- Full GitHub → sync → scan → AI investigation → approval → branch push → PR flow end to end.

### Manual actions required

- Review and apply migration `c4d9e7a21f05` during an approved deployment (backup and verify on PostgreSQL; tested here only on SQLite).
- Provide an authorized production admin session or read-only DB query to inspect `github_installations`/`repositories` for installation `193141957`.
- Inspect Render dashboard env/worker/service configuration for `SANDBOX_EXECUTION_ENABLED`, `SANDBOX_RUNNER_URL`, `SANDBOX_RUNNER_TOKEN`, `CODE_ARTIFACT_DIR`, and any separately deployed worker.
- Confirm GitHub App subscriptions (`installation`, `installation_repositories`, `push`, `pull_request`), permissions, and repository access.
- Decide whether to provision an isolated sandbox runner and worker service, including private-repo clone authentication design.
- If live verification is desired later, explicitly approve a safe staging/test-repo PR flow and a live Gemini smoke test with budget/timeout controls.
