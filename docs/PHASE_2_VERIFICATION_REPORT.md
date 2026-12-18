# Phase 2 Verification Report

**Verification date:** 2026-12-15 (initial Phase 2 verification and defect fixes); 2026-12-16 (final LLM usage and cost accounting integrity audit)  
**Repository:** `C:\Users\VasuDev\OneDrive\Desktop\AgentOPS`  
**Branch:** `clean-main`  
**Baseline HEAD:** `5088c1b` (`fix: harden GitHub webhook verification and add audit docs`; `origin/main` at same commit)  
**Working tree state:** Phase 2 changes, the final Phase 2 defect fixes, and the final LLM usage/cost accounting integrity audit are uncommitted/untracked on top of `5088c1b`; pre-existing staged files `README.md` and `docs/RENDER_DEPLOYMENT.md` preserved.  
**Scope:** Local code inspection, final Phase 2 defect fixes, LLM usage/cost accounting integrity audit, regression tests, lint, migration checks, secret scan, and official-documentation research. No commit, push, deploy, production migration, workflow, secret, permission, webhook change, or sandbox enablement was performed.

## 1. Git state

### 1.1 Before verification

- Branch: `clean-main`; `git log --oneline -5`:
  - `5088c1b (HEAD -> clean-main, origin/main, origin/HEAD) fix: harden GitHub webhook verification and add audit docs`
  - `0284f57 fix: harden GitHub App private key handling`
  - `085e3d2 Initial clean AgentOPS deployment snapshot`
- Staged (pre-existing): `README.md`, `docs/RENDER_DEPLOYMENT.md`.
- Unstaged modified: `backend/app/agents/orchestrator.py`, `backend/app/core/config.py`, `backend/app/llm/client.py`, `backend/app/schemas/code_intelligence.py`, `backend/app/services/code_capabilities.py`, `backend/app/services/code_finding_service.py`, `backend/app/services/github_service.py`, `backend/app/services/scan_queue.py`, `frontend/src/pages/CodeGithubPage.tsx`, `frontend/src/pages/CodePatchDetailPage.tsx`, `frontend/src/test/api.test.ts`.
- Untracked: `backend/migrations/versions/c4d9e7a21f05_add_created_at_indexes.py`, `backend/tests/github_test_utils.py`, `backend/tests/test_ai_workflow_integration.py`, `backend/tests/test_github_pull_requests.py`, `backend/tests/test_github_push_events.py`, `backend/tests/test_github_repository_sync.py`, `docs/GITHUB_INTEGRATION_VERIFICATION.md`, `docs/PHASE_2_IMPLEMENTATION_REPORT.md`, `docs/PRODUCTION_READINESS_GAPS.md`, `frontend/src/test/codeGithubPage.test.tsx`.
- No `.github` directory or workflow files existed.

### 1.2 After initial verification audit

- No source, test, migration, or existing documentation file was modified by that audit.
- Four new untracked documentation files were added by that audit: `docs/GITHUB_ACTIONS_FEASIBILITY.md`, `docs/GITHUB_ACTIONS_SECURITY_REVIEW.md`, `docs/FREE_TIER_COST_ESTIMATE.md`, `docs/PHASE_2_VERIFICATION_REPORT.md`.
- All previously staged, unstaged, and untracked files remain preserved; no reset, stash, clean, checkout, or discard was run.

### 1.3 After final Phase 2 defect fixes (this task)

- Files modified by this task:
  - Backend application: `backend/app/services/github_service.py`, `backend/app/llm/client.py`, `backend/app/schemas/audit.py`, `backend/app/repositories/audit.py`, `backend/app/services/audit_query_service.py`, `backend/app/schemas/agent.py`.
  - Backend tests: `backend/tests/test_github_repository_sync.py`, `backend/tests/test_llm_providers.py`, `backend/tests/test_gemini_provider.py`, `backend/tests/test_audit.py`, `backend/tests/test_ai_workflow_integration.py`.
  - Frontend: `frontend/src/lib/types.ts`, `frontend/src/pages/AuditPage.tsx`, `frontend/src/pages/InvestigationDetailPage.tsx`.
  - Documentation: `docs/PHASE_2_VERIFICATION_REPORT.md`, `docs/PRODUCTION_READINESS_GAPS.md`.
- No staged file, pre-existing unrelated modification, migration file, or production setting/data was changed. No commit, push, deploy, or migration application was performed.

### 1.4 After final LLM usage and cost accounting integrity audit (2026-12-16)

- Files modified by this audit:
  - Backend application: `backend/app/llm/base.py`, `backend/app/llm/client.py`, `backend/app/llm/gemini.py`, `backend/app/llm/mock.py`, `backend/app/llm/ollama.py`, `backend/app/llm/openai_provider.py`, `backend/app/db/models/audit.py`, `backend/app/repositories/audit.py`, `backend/app/schemas/audit.py`, `backend/app/schemas/agent.py`, `backend/app/schemas/dashboard.py`, `backend/app/services/audit_query_service.py`, `backend/app/services/investigation_service.py`, `backend/app/services/analytics_service.py`, `backend/app/services/report_service.py`.
  - Migration (new, local only): `backend/migrations/versions/d7f2a9c4b1e6_add_llm_usage_status.py`.
  - Backend tests: `backend/tests/test_llm_providers.py`, `backend/tests/test_gemini_provider.py`, `backend/tests/test_audit.py`, `backend/tests/test_ai_workflow_integration.py`.
  - Frontend: `frontend/src/lib/types.ts`, `frontend/src/lib/format.ts`, `frontend/src/pages/AuditPage.tsx`, `frontend/src/pages/InvestigationDetailPage.tsx`, `frontend/src/pages/dashboard/AdminHome.tsx`, `frontend/src/pages/dashboard/EngineerHome.tsx`, and new test `frontend/src/test/costAccounting.test.tsx`.
  - Documentation: `docs/PHASE_2_VERIFICATION_REPORT.md`, `docs/PRODUCTION_READINESS_GAPS.md`.
- All previously staged, unstaged, and untracked changes were preserved; no reset, stash, clean, checkout, discard, commit, push, deploy, production migration, workflow, secret change, or sandbox enablement was performed.

## 2. Phase 2 implementation verification

Legend: **VERIFIED** = code/tests verified locally; **PARTIALLY VERIFIED** = implemented with a noted gap or limitation; **NOT TESTED** = not executed live; **NOT IMPLEMENTED**; **BLOCKED**.

| # | Area | Status | Key files/functions and tests |
| --- | --- | --- | --- |
| 1 | GitHub installation and repository synchronization | **VERIFIED** (local code/tests); production installation `193141957` state **NOT TESTED** | `backend/app/services/github_service.py` (`GithubAppClient`, `GithubService.status`, `list_installations`, `connect_installation`, `disconnect_installation`, `discover`, `sync_repositories`, `_upsert_repository`); API `/api/v1/code/github/*`; `backend/tests/test_github_repository_sync.py` (11 tests), `test_github_install_state.py` (8 tests), `frontend/src/test/codeGithubPage.test.tsx` (15 tests) |
| 2 | Organization-scoped repository mapping | **VERIFIED** | `github_service.py` (`_get_installation(organization_id, installation_id)`, `_org_for_installation`, `connect_installation` cross-org claim guard, `_upsert_repository` scoped by organization); tests for org-scoped discovery/sync, inactive rejection, active-over-newer-revoked mapping, plus `backend/tests/test_multi_org.py` |
| 3 | Installation activation, suspension, and revocation handling | **VERIFIED** | `github_service.py` `_dispatch` `installation` branches (`deleted` → revoked + repositories disconnected, `suspend` → suspended + `suspended_at`, `unsuspend` → active, missing local installation → ignored/no crash); `test_installation_webhook_created_missing_deleted_is_safe_and_audited`, `test_github_install_state.py` |
| 4 | Repository add/remove webhook processing | **VERIFIED** (local code/tests) | `github_service.py` `_dispatch` `installation_repositories`: removals disconnect/disable scans, retain rows, audit `github.repository_removed`; additions upsert when credentials configured and audit `github.repository_added`. **Fixed:** the credential-less return now stamps `installation.last_synced_at = utcnow()` when at least one removal was processed locally (`changed`), so processed removals are reflected without credentials while skipped additions-only deliveries remain unstamped. Tests: `test_install_repositories_webhook_adds_removes_and_retains_history`, `test_install_repositories_webhook_without_credentials_notes_additions`, `test_install_repositories_webhook_without_credentials_removal_stamps_sync`, `test_install_repositories_webhook_without_credentials_additions_do_not_stamp_sync`, `test_install_repositories_webhook_configured_removal_stamps_sync`, `test_install_repositories_webhook_duplicate_delivery_changes_nothing`. |
| 5 | Push webhook filtering and job deduplication | **VERIFIED** | `github_service.py` `_on_push` (registered/active/`scan_enabled`/branch ref filtering, normalizes full name) calls `scan_queue.enqueue_scan(..., allow_blocked=True)`; `scan_queue.py` dedupes active queued/running job within window and records `scan.deduplicated`; tests `test_github_push_events.py` (7 functions / 11 parameterized cases) |
| 6 | Blocked scan job behavior when sandbox unavailable | **VERIFIED** | `scan_queue.py` `_build_job` (`sandbox_missing = mode == SANDBOX and not settings.sandbox_available` → `blocked`, `blocked_reason="sandbox_not_configured"`), settings requires execution flag + URL + token; `scan.blocked` audit; webhook `processed` separate from job state; tests `test_push_with_unavailable_runner_records_blocked_job_and_audit` (3 env states) |
| 7 | Audit event creation | **VERIFIED** | `github_service.py` (`record_repo_event`/`record_audit`), `scan_queue.py`; actions verified in tests: `github.installation_connected`, `github.installation_revoked`, `github.repositories_synced`, `github.repository_added`, `github.repository_removed`, `scan.queued`, `scan.deduplicated`, `scan.blocked`; existing audit tests pass |
| 8 | Pull request retry behavior | **VERIFIED** | `backend/app/services/code_finding_service.py` `request_pull_request` (retries `blocked`/`failed` record in place, refreshes branch/title/body, clears stale GitHub fields; terminal `open`/`merged`/`closed` return 409; approvals/reviewer rules immutable); `test_github_pull_requests.py` (7 cases) |
| 9 | GitHub branch existence verification before PR creation | **VERIFIED** (fake client tests; no live PR) | `github_service.py` `GithubAppClient.branch_exists` (GET `/repos/{owner}/{repo}/branches/{quote(branch,safe="")}`, 404/409 → false, other errors propagate), `GithubService.branch_exists`, `open_pull_request(..., verify_branch=True)` → `GithubBranchNotFound`; `test_github_pull_requests.py` branch encoding/404/409 and branch-verification-error retry tests |
| 10 | Patch lifecycle status clarity | **VERIFIED** (documented handoff; no auto-generation/push) | `backend/app/schemas/code_intelligence.py`, `backend/app/services/code_capabilities.py`, `backend/app/services/code_finding_service.py`, `frontend/src/pages/CodePatchDetailPage.tsx`; five stages: recommended (caller-supplied diff, not auto-generated), validated (static only/partial without sandbox), approved (immutable), pushed branch (external/manual), opened PR (server verifies branch). Existing tests pass. |
| 11 | Live LLM investigation integration and usage accounting | **VERIFIED** (offline mocked integration and pricing map); live Gemini **NOT TESTED** | Verified offline with mocked Gemini HTTP: `backend/app/llm/gemini.py`, `backend/app/llm/client.py` (`structured_messages` returns `(parsed, response)`, records `LLMUsageRecord`), `orchestrator.py` (`_refresh_usage`), `test_ai_workflow_integration.py` (4 tests covering pause/resume, per-step/run totals, cost, timeout degradation, config error failure usage, unpriced model flagging). **Fixed:** configured model `gemini-3.8-flash` now has official dated pricing from `https://ai.google.dev/gemini-api/docs/pricing` (checked 2026-12-15); unknown models return `None` from `estimate_cost()` and are exposed as `unpriced` instead of silently free. Live production Gemini call was still not executed. |
| 12 | Frontend repository sync and error handling | **VERIFIED** (mocked API tests; no live browser E2E) | `frontend/src/pages/CodeGithubPage.tsx` (status/install/discover/sync/disconnect flows; page-level sync error when modal closed; reset stale mutation errors/selection on dialog close/reopen; loading/empty/unconfigured states); `frontend/src/test/codeGithubPage.test.tsx` (15 tests), `frontend/src/test/api.test.ts` contract tests; `npm run build` passed |
| 13 | Alembic migration `c4d9e7a21f05` | **VERIFIED** (local temp SQLite) | `backend/migrations/versions/c4d9e7a21f05_add_created_at_indexes.py` (`revision="c4d9e7a21f05"`, `down_revision="a3f8c1d92e47"`, batch add/drop indexes `ix_github_install_states_created_at`, `ix_organization_invites_created_at`, `ix_code_artifacts_created_at`); single head; upgrade/current/check/downgrade/re-upgrade/check all exit 0. Not applied to production. |

### 2.1 Final Phase 2 defect fixes (this task)

#### Issue 1 — Repository removal webhook sync timestamp

- **Defect:** In `backend/app/services/github_service.py`, the credential-less path in `installation_repositories` handling applied repository removals locally and returned before updating `installation.last_synced_at`, leaving the sync timestamp stale when GitHub App credentials were unavailable.
- **Root cause:** The early return for `not settings.github_configured` sat before the shared `last_synced_at` update, even though removals need no GitHub credentials.
- **Fix:** The credential-less branch now sets `installation.last_synced_at = utcnow()` when `changed` is true (at least one repository removal was validated and processed locally) before returning the credential-missing note. Additions-only deliveries that are skipped because credentials are missing leave `last_synced_at` untouched because no synchronization completed. Repository rows are retained with `status=disconnected` and `scan_enabled=False` (removed repositories are never reactivated); `github.repository_removed` audit events are preserved; installation/organization isolation is unchanged; duplicate webhook delivery IDs short-circuit as `duplicate` before dispatch, so no state changes occur on redelivery.
- **Tests added** in `backend/tests/test_github_repository_sync.py`: `test_install_repositories_webhook_without_credentials_removal_stamps_sync`, `test_install_repositories_webhook_without_credentials_additions_do_not_stamp_sync`, `test_install_repositories_webhook_configured_removal_stamps_sync`, `test_install_repositories_webhook_duplicate_delivery_changes_nothing`.

#### Issue 2 — Gemini model pricing map

- **Defect:** The configured model `gemini-3.8-flash` was absent from `_PRICES` in `backend/app/llm/client.py`; `estimate_cost()` therefore recorded `0.0`, silently presenting unknown cost as free.
- **Official pricing evidence:** Source `https://ai.google.dev/gemini-api/docs/pricing` (section `#gemini-3.8-flash`), checked **2026-12-15**. Exact identifier: `gemini-3.8-flash`. Paid tier: input **$0.75 per 1M tokens** through 2026-12-31, **$1.50 per 1M** starting 2027-01-01; output (including thinking tokens) **$3.75 per 1M** through 2026-12-31, **$7.50 per 1M** starting 2027-01-01. Batch and context-caching rates apply only to those modes; AgentOPS uses synchronous `generateContent` calls, so standard input/output list prices are used. The Standard free tier is listed as free of charge (with product-improvement data usage); the estimator records paid-tier list price, so actual billed cost can be `$0` on the free tier. No pricing was invented or guessed.
- **Fix:** `backend/app/llm/client.py` now declares `PRICING_SOURCE_URL`, `PRICING_LAST_VERIFIED = date(2026, 12, 15)`, and pricing statuses `priced`, `unpriced`, `zero_usage`. `_DATED_PRICES` stores the `gemini-3.8-flash` tiers and `price_per_million()` selects by UTC date. `normalize_model_name()` strips whitespace and one optional `models/` prefix; snapshot/version suffixes (for example `-001`, `-preview`) and case variants are not guessed and stay unpriced. `estimate_cost()` returns `float | None` (`None` when no verified price exists); `offline-simulation` remains explicitly zero-priced. `LLMClient._record()` keeps the backward-compatible numeric `estimated_cost_usd` column (`0.0` fallback for unknown models) and logs an `llm_usage_unpriced_model` warning; pricing status is derived from stored model and token counts.
- **Additive API/UI contracts:** `LLMUsageResponse.pricing_status`, `AgentRunResponse.pricing_status`, `AgentUsageBreakdown.unpriced_calls`, and `UsageSummary.unpriced_calls` were added without changing existing fields. Frontend types make the new fields optional; `AuditPage.tsx` displays `Unpriced` for unpriced ledger rows and unpriced-call counts, and `InvestigationDetailPage.tsx` displays `Unpriced` when `pricing_status === 'unpriced'`.
- **Configured-model cost status:** `gemini-3.8-flash` is **known/priced** at the paid-tier list prices above (dated change on 2027-01-01). Unknown models and snapshot aliases are **unknown (`unpriced`)**. At the time of the defect fix, zero-token calls (including failures with no provider usage) were labelled `zero_usage`; this was corrected by the final usage/cost accounting integrity audit in section 2.2, which labels missing provider usage as `usage_unknown` and reserves `zero_usage` for provider-confirmed zero tokens. The numeric cost column remains `0.0` for unpriced and usage-unknown rows to preserve compatibility.
- **Tests added/updated:** `backend/tests/test_llm_providers.py`: updated `test_estimate_cost_knows_openai_and_refuses_to_guess`; added `test_estimate_cost_uses_official_dated_gemini_pricing`, `test_model_name_aliases_and_unpriced_variants_are_handled_explicitly`, `test_usage_pricing_status_distinguishes_zero_usage_and_unknown_models`, `test_unknown_model_usage_is_recorded_as_unpriced_not_free`, `test_failed_json_parse_retains_reported_usage_and_cost`, `test_missing_usage_records_zero_tokens_as_zero_usage`, `test_timeout_failure_retains_usage_row_with_zero_usage`, `test_usage_rows_remain_append_only_across_calls`. `backend/tests/test_gemini_provider.py`: updated `test_structured_call_records_usage_and_priced_cost`; added `test_gemini_missing_usage_metadata_records_zero_usage`, `test_gemini_malformed_json_failure_retains_reported_usage`, `test_gemini_timeout_records_failed_usage_row`. `backend/tests/test_audit.py`: added `test_usage_ledger_distinguishes_priced_unpriced_and_zero_usage` and `unpriced_calls` assertions. `backend/tests/test_ai_workflow_integration.py`: added `test_gemini_unpriced_model_is_flagged_and_not_reported_as_free` and pricing-status assertions.

#### Issue 3 — Cost accounting safety

- **Per-step and run totals:** Verified unchanged and correct; `_refresh_usage` filters step totals by `agent_step_id` and run totals by `agent_run_id`, summing each usage row once (no double counting).
- **Regression coverage added:** unknown models are recorded `unpriced` rather than reported as free; failed JSON parsing retains provider-reported usage and cost; timeouts/network failures retain failed usage rows; usage rows remain append-only across calls; existing API fields remain backward-compatible with additive pricing-status fields. (The initial defect fix recorded timeout/network failures and missing usage metadata as `zero_usage`; this was superseded by section 2.2, where those cases are `usage_unknown`.)

### 2.2 Final LLM usage and cost accounting integrity audit (2026-12-16)

The prior defect fix recorded timeout/network failures without provider usage as `zero_usage`, which falsely implied the provider confirmed zero token usage. This audit separates four durable accounting states:

| State | Meaning | Numeric `estimated_cost_usd` | Part of known spend? |
| --- | --- | --- | --- |
| `priced` | Provider usage metadata was reported and a verified price exists for the model. | Estimated list-price cost | Yes (known) |
| `unpriced` | Provider usage metadata was reported, but no verified price exists for the model. | `0.0` compatibility sentinel | No |
| `zero_usage` | Provider explicitly reported zero prompt and completion tokens. | `0.0` | Yes (confirmed zero) |
| `usage_unknown` | Token usage could not be determined because the provider returned no usage metadata (timeout, network error, missing metadata, failure before usage was reported). | `0.0` compatibility sentinel | No |

- **Provider and transport semantics:** `LLMProvider.complete()` extracts provider usage before raising on timeout, network error, HTTP/provider error, blocked response, or completion validation failure; `LLMResponse` and `LLMError` carry `usage_reported` (default `False`) plus prompt/completion tokens. Failed attempts with reported usage preserve those tokens; retries accumulate reported usage across attempts and mark the aggregate unreported if any attempt lacked metadata. A timeout or network error without usage metadata therefore yields `usage_unknown`, never `zero_usage`. A failed call that still returned actual provider token usage (for example a blocked Gemini response with `usageMetadata`) preserves its tokens and cost and keeps `priced` or `unpriced`. A known zero-token response is `zero_usage`. Token counts and costs are never guessed.
- **Persistence and backward compatibility:** `llm_usage_records.usage_status` (nullable `String(24)`, additive local migration `d7f2a9c4b1e6`, `down_revision = c4d9e7a21f05`) stores the state at write time with every append-only usage row. No existing column or API field was removed or renamed. Legacy rows with `usage_status IS NULL` are classified at read time by `persisted_usage_status()`: nonzero tokens → `priced`/`unpriced` by model pricing; zero tokens → `usage_unknown` (legacy zero-token rows are never assumed to be confirmed zero). Stored valid statuses win; unknown status values fall back conservatively to `usage_unknown`.
- **API contracts:** Existing fields remain (`estimated_cost_usd`, `total_tokens`, `calls`, `unpriced_calls`, `pricing_status`). Additive fields: `priced_calls`, `zero_usage_calls`, `usage_unknown_calls`, and `cost_complete` on usage summary/by-agent/run/performance responses, `step.pricing_status`, and `*_window` counterparts on `DashboardSummary`. Rollup precedence is `usage_unknown > unpriced > priced > zero_usage`; `cost_complete` is `false` when any unpriced or usage-unknown call exists. Numeric `estimated_cost_usd = 0.0` is a compatibility value for unpriced/usage-unknown rows and is never proof of free usage without the status fields.
- **Consumer audit:** Backend consumers check the state and completeness rather than treating `0.0` as free: `backend/app/repositories/audit.py` (`status_groups`), `backend/app/schemas/audit.py`, `backend/app/schemas/agent.py`, `backend/app/schemas/dashboard.py`, `backend/app/services/audit_query_service.py`, `backend/app/services/investigation_service.py`, `backend/app/services/analytics_service.py`, and `backend/app/services/report_service.py`. Per-step totals remain scoped to `agent_step_id` and run totals to `agent_run_id` over the same append-only rows, so totals are not double-counted. Frontend consumers: `frontend/src/lib/types.ts`, `frontend/src/lib/format.ts` (`pricingStatusLabel`), `frontend/src/pages/AuditPage.tsx` (incomplete-cost indicator, known-token hint, `Unpriced`/`Unknown` ledger cells), `frontend/src/pages/InvestigationDetailPage.tsx` (unknown/unpriced indicators and `Incomplete · N unpriced · M unknown usage excluded`), and `frontend/src/pages/dashboard/AdminHome.tsx` / `EngineerHome.tsx` (incomplete/cost-coverage indicators). Unknown cost is never silently summed and labelled as a complete total.
- **Pricing assumptions and accounting limitations:** Estimates use published paid-tier list prices (source `https://ai.google.dev/gemini-api/docs/pricing`, verified 2026-12-15), including the dated `gemini-3.8-flash` tier change on 2027-01-01 UTC. These are paid-tier list-price estimates, **not actual invoice amounts**, and they **do not prove whether a particular account used the free tier** (which may bill `$0`). Batch/caching discounts, SDK-internal retries, committed-use discounts, taxes, and provider-side rounding are not modelled. Token counts are only those reported by provider metadata.
- **Regression tests added/updated:** `backend/tests/test_llm_providers.py` (priced success, explicit zero-token response, unknown model pricing with known usage, success without usage metadata → `usage_unknown`, timeout without usage, network error without usage, failed response with actual usage preserved, retry usage accumulation, JSON parse error retaining reported usage, mixed accounting states), `backend/tests/test_gemini_provider.py` (equivalent provider-specific cases including blocked-response usage and retry accumulation), `backend/tests/test_audit.py` (`test_usage_ledger_distinguishes_four_accounting_states` ledger, summary, and by-agent counts/`cost_complete`), `backend/tests/test_ai_workflow_integration.py` (priced run completeness, timeout run `usage_unknown`, resumed mixed run with per-step/run totals not double-counted and summary counts/`cost_complete`), and `frontend/src/test/costAccounting.test.tsx` (state labels, AuditPage incomplete/unknown/unpriced/zero display, InvestigationDetailPage unknown/incomplete and complete-cost display).

## 3. `_refresh_usage` code review (Part 2)

**Result: VERIFIED — implementation is correct; no fix was required.**

Inspected `backend/app/agents/orchestrator.py` lines 564–585, `backend/app/llm/client.py`, `backend/app/llm/base.py`, `backend/app/llm/gemini.py`, `backend/app/db/models/audit.py`, `backend/app/db/models/agent.py`, and `backend/tests/test_ai_workflow_integration.py`.

| Check | Result |
| --- | --- |
| Each step only receives usage belonging to that step | **VERIFIED** — step query filters `LLMUsageRecord.agent_step_id == step.id`; agents construct `LLMClient` with `agent_step_id=step.id`. |
| Total usage is not double-counted | **VERIFIED** — run totals query filters `LLMUsageRecord.agent_run_id == self.run.id` and sums each usage row once; step totals use a separate query and are not added into run totals. Cost is summed once at run level (`func.sum(LLMUsageRecord.estimated_cost_usd)`), rounded to 6 decimals. |
| Missing usage fields handled safely | **VERIFIED** — SQL `coalesce` to `0`/`0.0` plus `int(... or 0)` / `float(... or 0.0)` guards; `_record` defaults token/cost fields to 0. |
| Failed/timed-out LLM calls accounted for correctly where usage is available | **VERIFIED** — `structured_messages` records `LLMUsageRecord` on `LLMError` with `success=False`; tokens are taken from the response when present (e.g., JSON parse failure after a response retains provider-reported usage), otherwise tokens are 0 with status `usage_unknown` (section 2.2), never confirmed `zero_usage`; timeout/transient retries record failed usage rows per failed call and later successful rows; configuration errors propagate immediately with failed usage record. Tests assert failure rows `success=False`, total tokens 0 when no response, timeout retry counts, and degraded flags. |
| Existing usage records not accidentally overwritten | **VERIFIED** — `_record` always inserts a new `LLMUsageRecord` row (append-only); no update/overwrite path. |
| Tests verify both per-step and overall totals | **VERIFIED** — `test_ai_workflow_integration.py`: step `tokens_used` `[1100]*4` (1000 prompt + 100 completion per call), action step 0, run totals `4000`/`400`, cost equals `estimate_cost(_MODEL, 4000, 400) > 0`; resumed run step totals and run totals `6000`/`600`; 6 successful usage rows. |

**Prior related limitation (resolved in final defect fixes):** At the time of the initial `_refresh_usage` review, `estimate_cost` used an explicit `_PRICES` map with an unknown-model fallback of `0.0`, and configured `llm_model = "gemini-3.8-flash"` was absent from that map, so recorded cost for the configured model was `$0.00` (tests used `gemini-2.0-flash`). This is now fixed as described in section 2.1 (Issue 2): `gemini-3.8-flash` has official dated paid-tier pricing, unknown models return `None` and are surfaced as `unpriced`, and zero-token rows are distinguished as `zero_usage`. `docs/FREE_TIER_COST_ESTIMATE.md` was not modified by this task and may still describe the earlier assumption; section 2.1 and `docs/PRODUCTION_READINESS_GAPS.md` are authoritative for the fix.

## 4. Local verification commands and results (Part 3)

All commands run from the repository root on Windows PowerShell unless noted. Exit codes captured from the shell.

### 4.1 Backend tests

- Command (from `backend/`): `.\.venv\Scripts\python.exe -m pytest -o addopts="" -p no:cacheprovider`
- Result (final usage/cost accounting audit run, 2026-12-16): **337 passed, 1 skipped, 538 warnings in 119.95s**; exit code **0**. (The earlier final defect-fix run was 326 passed, 1 skipped.)
- Coverage: full backend pytest suite including the new repository-sync, pricing, audit API, Gemini provider, and workflow regression tests.
- Warnings are third-party deprecation warnings (LangSmith/LangGraph); the single skip is pre-existing.

### 4.2 Ruff lint

| Command | Result | Exit code |
| --- | --- | --- |
| `.\.venv\Scripts\python.exe -m ruff check app tests` | All checks passed (final audit run, 2026-12-16) | 0 |
| `.\.venv\Scripts\python.exe -m ruff check migrations\versions\c4d9e7a21f05_add_created_at_indexes.py` | All checks passed | 0 |
| `.\.venv\Scripts\python.exe -m ruff check migrations\versions\d7f2a9c4b1e6_add_llm_usage_status.py` | All checks passed | 0 |
| `.\.venv\Scripts\python.exe -m ruff check app tests migrations` | 191 errors, all in pre-existing generated migration files (e.g., `8b16878b9c53`, `76e7281e8895`, `8bdb180c0db9`, `a3f8c1d92e47`); none in `app`, `tests`, or the new migrations | 1 |

### 4.3 Alembic migration checks (temporary local SQLite database only)

Set `DATABASE_URL=sqlite:///./_tmp_migration_check.db` for the check; temporary DB deleted afterward.

| Command | Result | Exit code |
| --- | --- | --- |
| `alembic history` | head is `d7f2a9c4b1e6` (single head; `c4d9e7a21f05 -> d7f2a9c4b1e6`); chain also contains `a3f8c1d92e47 -> c4d9e7a21f05` | 0 |
| `alembic upgrade c4d9e7a21f05` + insert legacy zero-token usage row | legacy row seeded before the new revision | 0 |
| `alembic upgrade head` | applied `d7f2a9c4b1e6`; `llm_usage_records.usage_status` column present (nullable); legacy row preserved with `usage_status = NULL` | 0 |
| `alembic check` | `No new upgrade operations detected.` | 0 |
| `alembic downgrade c4d9e7a21f05` | `usage_status` dropped; legacy row preserved (`total_tokens = 0`) | 0 |
| `alembic upgrade head` | re-applied cleanly; column restored; legacy row preserved (`usage_status = NULL`) | 0 |
| temp DB cleanup | `_tmp_migration_check.db` deleted (`TMP_DB_EXISTS=False`) | 0 |

Also re-run during the final defect-fix verification for `c4d9e7a21f05` on a fresh temporary SQLite database (upgrade/check/downgrade/re-upgrade all exit 0). Earlier report rows describing `c4d9e7a21f05` as head are historical; the current head is `d7f2a9c4b1e6`. No production database was accessed or migrated. SQLite differs from production PostgreSQL; PostgreSQL migrations must still be verified in an approved deployment window.

### 4.4 Frontend tests, TypeScript, and production build

| Command (from `frontend/`) | Result | Exit code |
| --- | --- | --- |
| `npm test -- --reporter=basic` | 7 test files, 40 tests passed (6.55s) in the final audit run; only React Router future-flag warnings | 0 |
| `npx tsc -b --force` | TypeScript check passed (final audit run) | 0 |
| `npm run build` (`tsc -b && vite build`) | Vite 5.4.21, 2256 modules transformed, built in 10.61s; `frontend/dist` produced (final audit run) | 0 |

Build output sizes (final audit run): CSS 38.46 kB, query chunk 42.09 kB, react chunk 164.59 kB, index JS 392.77 kB, charts 424.76 kB. `frontend/dist` is git-ignored.

### 4.5 Git whitespace checks

| Command | Result | Exit code |
| --- | --- | --- |
| `git diff --check` | no whitespace errors | 0 |
| `git diff --cached --check` | no whitespace errors | 0 |

### 4.6 Secret scan of changed/untracked files

- Scanned all **52** changed/untracked project files in `git status` during the final audit run (including untracked docs, migration, and tests; inline scan, no scan script left behind) with redacted patterns (Google API key shape, private key blocks, GitHub/OpenAI/AWS/Slack token shapes, JWT literals, hardcoded secret assignments). Only file, line, and pattern labels were printed; no secret values were displayed.
- Total pattern hits: **14**, all manually inspected and classified as synthetic/test/development placeholders only:
  - `backend/app/core/config.py:18`: pre-existing dev-only insecure default sentinel (not a real credential).
  - `backend/tests/test_github_push_events.py:41`: synthetic test-only webhook secret placeholder.
  - `backend/tests/test_github_repository_sync.py:339,446,485,534,566,612,679`: synthetic test-only webhook secret placeholders.
  - `backend/tests/test_llm_providers.py:177,344,747,765,769`: synthetic test-only OpenAI-shaped key placeholders and redaction test literals used to assert redaction/non-leakage.
- **0 real credentials found.** No environment, `.env`, secret, or production configuration file was read or modified. Secret values are not reproduced in this report. (The earlier 37-file / 17-hit count was from the final defect-fix scan; the file set changed after the usage/cost audit.)
- The documentation files contain no credentials.

## 5. Findings and gaps

| Finding | Status |
| --- | --- |
| Phase 2 verification areas 1–3, 5–10, 12–13 | **VERIFIED** (local code/tests; production live state/PR/live Gemini not executed) |
| Repository add/remove webhook `last_synced_at` edge without credentials | **VERIFIED FIXED** (credential-less removal stamps sync; additions-only skipped stays unstamped; configured removal and duplicate-delivery tests pass) |
| Live LLM investigation and configured-model cost estimation | **VERIFIED** (offline mocked integration; official `gemini-3.8-flash` pricing added, checked 2026-12-15); live Gemini **NOT TESTED** |
| `_refresh_usage` per-step/run accounting and cost accounting safety | **VERIFIED** (per-step/run totals not double-counted; unknown pricing explicit `unpriced`; failed/timeout usage retained; append-only ledger; additive backward-compatible API fields) |
| Final LLM usage/cost accounting integrity audit (four states, persistence, API/UI consumers, local migration `d7f2a9c4b1e6`) | **VERIFIED** (timeouts/network failures/missing metadata are `usage_unknown`, explicit zero is `zero_usage`, failed calls with usage preserved, all consumers distinguish states and incomplete totals; local temp SQLite upgrade/check/downgrade/re-upgrade passed; production migration NOT applied) |
| Full backend pytest, frontend tests/tsc/build, ruff app/tests, migration chain on temp SQLite, git diff checks, changed-file secret scan | **VERIFIED** (exit 0 as listed; 337 passed / 1 skipped backend; 40 frontend tests; no real secrets) |
| Ruff over all migrations | **BLOCKED** by 191 pre-existing lint errors in generated migration files (exit 1); not introduced by Phase 2 |
| Production installation `193141957` ownership/status and production Render env/worker config | **NOT TESTED** (requires authorized production read; no credentials guessed/accessed) |
| Live GitHub PR creation, live Gemini call, live browser E2E against GitHub | **NOT TESTED** |
| Production background worker and sandbox runner infrastructure | **NOT IMPLEMENTED** / **BLOCKED** (sandbox execution remains disabled) |
| GitHub Actions integration (workflow, dispatch, callback, OIDC verification) | **NOT IMPLEMENTED** (research only) |

## 6. Remaining blockers and limitations

- No deployed background worker (Render blueprint has no worker; Render Free does not offer free background workers).
- No sandbox runner host/service; sandbox execution disabled; private repository clone auth design absent.
- Migrations `c4d9e7a21f05` and `d7f2a9c4b1e6` not applied to production; production PostgreSQL verification pending.
- Live Gemini and live PR flows not executed.
- Automated patch generation/apply/commit/push not implemented (manual/external handoff).
- Production GitHub installation mapping needs authorized verification.
- Vercel Hobby non-commercial/AI-training terms and Render Free/Gemini free-tier limits constrain production/commercial use.
- If GitHub Actions is adopted: OIDC/callback validation, replay protection, untrusted input handling, workflow pinning, and permissions are not implemented.
- **Pricing/cost limitations:** `gemini-3.8-flash` estimates use the official paid-tier list price checked 2026-12-15 ($0.75 input / $3.75 output per 1M through 2026-12-31, changing to $1.50 / $7.50 from 2027-01-01 UTC). These are **paid-tier list-price estimates, not actual invoice amounts**, and they **do not prove whether a particular account used the free tier**, which may bill `$0`; batch/caching modes the synchronous client does not use, taxes, committed-use discounts, and provider-side rounding are also not modelled. The pricing map covers only explicitly listed model IDs; snapshot/version suffixes and case variants stay `unpriced` rather than guessed. Usage accounting uses four states: `priced` (known tokens + known price), `unpriced` (known tokens + unknown price), `zero_usage` (provider explicitly confirmed zero tokens), and `usage_unknown` (provider gave no usage metadata, e.g. timeout/network failure/missing metadata). The numeric `estimated_cost_usd` column remains `0.0` as a compatibility sentinel for `unpriced` and `usage_unknown` rows; consumers must use `pricing_status`, the per-state call counts, and `cost_complete` (not the numeric value alone) to distinguish actual zero from unpriced/unknown. Legacy zero-token rows with no stored status are classified `usage_unknown`, not confirmed zero. Unknown cost is excluded from known subtotals and flagged incomplete rather than silently summed as zero.

## 7. Explicit confirmations

- No production changes made.
- No deployment performed.
- No migration applied to production; migration checks used a temporary local SQLite database only (deleted afterward).
- No GitHub Actions workflow created or triggered.
- No secrets modified.
- No sandbox execution enabled.
- No commit or push performed.
- All existing staged, unstaged, and untracked user changes preserved.
