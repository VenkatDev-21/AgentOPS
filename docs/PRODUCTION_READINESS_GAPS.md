# Production Readiness Gaps

**Date:** 2026-12-15 (initial); 2026-12-16 (final LLM usage/cost accounting integrity audit)  
**Baseline:** Phase 2 working-tree changes, final Phase 2 defect fixes, and the final LLM usage/cost accounting integrity audit on top of `5088c1b` (uncommitted, not pushed, not deployed)  
**Related documents:** `docs/GITHUB_INTEGRATION_VERIFICATION.md`, `docs/PHASE_2_IMPLEMENTATION_REPORT.md`, `docs/PHASE_2_VERIFICATION_REPORT.md`

This document lists what is still missing before AgentOPS Intelligence can be considered production-ready for the full GitHub-to-PR flow. It distinguishes gaps closed in Phase 2 from open deployment blockers and manual actions.

## 1. Closed in Phase 2 (application-level)

- Repository discovery/sync/upsert organization mapping, manual repository linking, default branch/metadata mapping, `scan_enabled` preservation, archived/disconnected transitions, and `installation_repositories` added/removed handling with retained history.
- Installation webhook status preservation (`ignored` not overwritten) and active/suspended installation preference over revoked rows.
- Push acknowledgement vs scan job state separation; queued, blocked, deduplicated, and ignored push scenarios; blocked audit events; sandbox availability requires execution enablement + runner URL + runner token.
- Blocked/failed pull-request in-place retry with preserved immutable approvals and reviewer rules; real GitHub branch-existence verification before PR creation; terminal-state conflict protection.
- Truthful patch-to-branch handoff copy and UI states; no fabricated validation/remediation success.
- Code-finding live LLM calls routed through `LLMClient` with token/cost/usage accounting; per-step token inflation fixed; mocked Gemini error/timeout/pause-resume integration tests.
- Frontend `CodeGithubPage` error surfacing, stale error reset, selection cleanup, and regression tests; frontend production build passes.
- Alembic model/migration drift fixed with migration `c4d9e7a21f05` (three missing `created_at` indexes).
- Final Phase 2 defect fix: `installation_repositories` removals now stamp `github_install_states.last_synced_at` in the credential-less path when a removal was validated and processed locally; additions-only skipped deliveries stay unstamped; history retention, `github.repository_removed` audit events, organization isolation, disconnected/non-reactivated state, and duplicate-delivery idempotence are preserved and covered by regression tests.
- Final Phase 2 defect fix: configured Gemini model `gemini-3.8-flash` now has official dated pricing from `https://ai.google.dev/gemini-api/docs/pricing` (checked 2026-12-15): paid-tier input $0.75/1M and output $3.75/1M through 2026-12-31, $1.50/1M and $7.50/1M from 2027-01-01. The estimator records paid-tier list price; free-tier actual billing may be $0.
- Final Phase 2 defect fix: unknown model pricing is no longer silently reported as free. API/ledger rows expose additive `pricing_status` (`priced`, `unpriced`, `zero_usage`) and `unpriced_calls` while keeping numeric `estimated_cost_usd` backward-compatible (`0.0` fallback). Per-step/run totals, failed/timeout usage retention, and append-only usage rows are covered by regression tests.
- Final LLM usage and cost accounting integrity audit: timeout/network failures and any call where the provider returned no usage metadata are now recorded as `usage_unknown`, never as confirmed `zero_usage`; `zero_usage` is reserved for provider-confirmed zero token usage. Failed calls that carry actual provider usage preserve those tokens and cost. The state is persisted in nullable `llm_usage_records.usage_status` from additive local migration `d7f2a9c4b1e6` (legacy rows classified conservatively: nonzero tokens by pricing, zero tokens as `usage_unknown`). API responses add `priced_calls`, `zero_usage_calls`, `usage_unknown_calls`, `cost_complete`, `step.pricing_status`, and dashboard `*_window` counterparts while keeping existing fields. Backend and frontend consumers distinguish all four states and show explicit incomplete/unknown cost indicators instead of summing unknown cost as zero.

## 2. Open deployment blockers (prioritized)

### P0 — Blocks real scanning and automation

1. **No deployed background worker.** `backend/app/worker/scan_worker.py` exists locally and `docker-compose.yml` defines a worker, but the checked-in `render.yaml` defines only PostgreSQL and the web API. Queued scan jobs created by webhooks or dashboard actions will not be claimed until a worker process is deployed and configured.
2. **No sandbox runner service or host.** `SandboxExecutor` is a fail-closed HTTP client for `POST /v1/scan` using `SANDBOX_RUNNER_URL` + bearer `SANDBOX_RUNNER_TOKEN`; no runner implementation or infrastructure exists in this repository or deployment. Sandbox execution remains disabled; no repository scan can run and no findings are produced from real repositories.
3. **Private repository clone authentication is undefined.** The dispatch payload includes `clone_url`, but there is no credential path that lets the runner clone private repositories without exposing installation tokens to untrusted code. A design (short-lived scoped credentials, ephemeral clones, secret isolation) is required before private repos can be scanned.
4. **Production GitHub installation mapping is unverified.** Installation `193141957` ownership, status, and repository rows have not been independently confirmed because production admin endpoints return HTTP 401 without an authorized session and no production DB read was available. Reported webhook results are user-reported, not freshly verified.
5. **Production migrations not applied.** New migrations `c4d9e7a21f05` (created_at indexes) and `d7f2a9c4b1e6` (nullable `llm_usage_records.usage_status`) have only been validated on fresh temporary SQLite databases. They must be reviewed and applied to the production PostgreSQL database during an approved deployment window, with backup and post-upgrade `alembic check`.

### P1 — Blocks full end-to-end workflow verification

6. **Live Gemini investigation not verified.** Offline mocked integration passes (pause/resume, timeout degradation, config errors, usage/cost states, key non-leakage), and configured model `gemini-3.8-flash` now uses official paid-tier list pricing checked 2026-12-15 (see section 1), but no real Gemini call was made in Phase 2. Real quota, model availability, latency, actual billed cost (estimated list-price figures are not actual invoice amounts and do not prove whether the account used the free tier), and quality remain unverified.
7. **Live GitHub PR creation not verified.** Retry and branch verification logic is tested with a fake GitHub client; no real PR was created. Real GitHub App permissions, branch protection, and PR creation responses remain unverified against an actual repository.
8. **Automated patch generation/validation/branch push not implemented.** AgentOps stores caller-supplied diffs, validates statically (partial without sandbox), records immutable approvals, and verifies an externally pushed branch before PR creation. It does not generate remediation diffs automatically, apply patches, commit, or push branches. The handoff is manual/external by design in Phase 2.
9. **Render/push configuration reconciliation.** Reported production `push` webhook returning `processed` is compatible with queued, blocked, or deduplicated jobs under new code but is not evidence a scan ran. The Render dashboard may contain settings not reflected in `render.yaml`; sandbox env vars, worker service, `CODE_ARTIFACT_DIR`, and GitHub App subscriptions/permissions need audit.
10. **Artifact storage disabled in production blueprint.** Checked-in `render.yaml` has `CODE_ARTIFACT_DIR=""`, so report/artifact persistence is unavailable in that configuration.

### P2 — Verification and operational hardening

11. **No live browser E2E against GitHub.** Frontend tests mock the API in jsdom; a browser walkthrough of connect → discover → sync → disconnect with a non-production GitHub App installation has not been performed.
12. **No staging end-to-end run.** The chain `GitHub webhook → repository sync → scan execution → finding → AI investigation → patch/approval → branch push → PR creation` has not been executed end to end against a disposable staging repository.
13. **Offline Alembic SQL generation limitation.** `alembic upgrade head --sql` fails under SQLite batch reflection on `repositories`; production PostgreSQL migration should be generated/reviewed with a live staging DB or PostgreSQL-specific dry run.
14. **Secret-scan fixture handling.** Full-repo redacted scan only matches pre-existing synthetic fixtures in `demo_fixtures.py` and several tests (`test_finding_redaction.py`, `test_knowledge.py`, `test_llm_providers.py`, `test_logs.py`). None are Phase 2 changes and no values were printed, but a CI allowlist/baseline or fixture renaming is advisable to prevent false positives in automated scanning.
15. **Production data/state checks.** No production incident, scan, PR, or database write was performed in Phase 2; any live smoke test needs explicit approval and a test repository/incident scope.
16. **Pricing and cost-estimation limitations.** Usage accounting distinguishes four states: `priced` (known tokens and verified model price), `unpriced` (known tokens, no verified price), `zero_usage` (provider explicitly confirmed zero tokens), and `usage_unknown` (provider returned no usage metadata, e.g. timeout, network error, or missing metadata; legacy zero-token rows with no stored status are also treated as `usage_unknown`). `estimated_cost_usd = 0.0` is a backward-compatible numeric sentinel for `unpriced` and `usage_unknown` rows and must not be read as free usage; consumers must use `pricing_status`, per-state call counts, and `cost_complete`, and surfaces show incomplete/unknown cost rather than a complete total when unpriced or unknown calls exist. The pricing map covers only explicitly listed model IDs; snapshot/version suffixes and case variants remain `unpriced` rather than guessed. Estimates use paid-tier list prices, including a dated tier change for `gemini-3.8-flash` on 2027-01-01 UTC; these are **paid-tier list-price estimates, not actual invoice amounts**, and they **do not prove whether a particular account used the free tier** (which may bill `$0`). Batch/caching discounts, SDK-internal retries, committed-use discounts, taxes, and provider-side rounding are not modelled, and pricing must be re-verified against official Google documentation before relying on cost reports.

## 3. Manual actions required before deployment

1. Review the uncommitted Phase 2 changes and commit/push only after explicit approval (nothing was pushed or deployed).
2. Apply migrations `c4d9e7a21f05` and `d7f2a9c4b1e6` to the production database in an approved window; back up first and run `alembic check` after upgrade.
3. Provide an authorized production admin session or read-only SQL access to verify installation `193141957`, its organization, status, and repository mappings.
4. Audit Render dashboard and blueprint: worker service, `SANDBOX_EXECUTION_ENABLED`, `SANDBOX_RUNNER_URL`, `SANDBOX_RUNNER_TOKEN`, `CODE_ARTIFACT_DIR`, and LLM/GitHub secrets presence (never print values).
5. Confirm GitHub App webhook subscriptions (`installation`, `installation_repositories`, `push`, `pull_request`), permissions, and repository access for the production app.
6. Approve and provision an isolated sandbox runner and worker only after private-clone-auth and secret-isolation design is reviewed; keep sandbox execution disabled until then.
7. Approve any live Gemini smoke test and test-repository PR flow separately, with budget/timeout limits and rollback plan.
8. If automated secret scanning is added to CI, baseline or allowlist the pre-existing synthetic fixtures.
9. Re-verify the official Gemini pricing table before 2027-01-01 (dated `gemini-3.8-flash` tier change) and whenever Google updates pricing; confirm API/UI consumers handle the additive `pricing_status`, per-state call counts, and `cost_complete` fields, and remember paid-tier list-price estimates are not actual invoice amounts and do not prove whether an account used the free tier.

## 4. Recommended next phase (Phase 3)

**Phase 3 — Controlled Sandbox, Worker, and Staging End-to-End Readiness**

1. Implement or integrate a real isolated sandbox runner matching the `POST /v1/scan` contract, fail-closed auth, resource/time limits, and no-secret-in-container guarantees; keep execution disabled by default.
2. Design and implement private repository clone authentication with short-lived credentials and strict secret isolation.
3. Add a worker service to deployment manifests/compose for staging with health/lease metrics, still leaving execution disabled unless explicitly configured.
4. Apply and verify `c4d9e7a21f05` and `d7f2a9c4b1e6` in a controlled staging/production deployment window.
5. Run a supervised staging end-to-end test against a disposable repository: webhook → sync → scan → finding → mocked or budget-limited live AI investigation → approval → external branch push → branch-verified PR creation.
6. Add live browser E2E for the GitHub connection page and patch handoff UI.
7. Introduce CI gates: full backend/frontend tests, ruff, build, Alembic check against a real database, and secret scanning with a reviewed fixture baseline.

Do not enable sandbox execution, execute untrusted repository code, create production PRs, or modify production data without explicit approval.
