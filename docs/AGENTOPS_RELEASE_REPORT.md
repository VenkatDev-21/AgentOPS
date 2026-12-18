# AgentOPS Intelligence — Release Report

> **HISTORICAL SNAPSHOT (2026-12-16).** Written before the cleanup that removed the legacy
> operational incident product, the `viewer` role, the payment-reliability checks, the
> GuardKnight demo content and standalone reporting. Entries about those removed features
> (for example `payment_checks.py`, `PAY-*` rules, `api.code.payments.run`, and the
> `viewer` role) are retained as a historical record only. See `README.md` for the current
> product surface.

Date prepared: 2026-12-16
Workspace: `C:\Users\VasuDev\OneDrive\Desktop\AgentOPS`
Target deployment: Vercel frontend (`https://agentops-intelligence.vercel.app/`) + Render backend (`https://agentops-intelligence-api.onrender.com/`) with Render PostgreSQL and Gemini.

> Current release state: implementation and verification are complete locally, **not committed, not pushed, not deployed and not migrated in production**. Production was inspected read-only and is healthy on the previously deployed code. The blockers that must be cleared before publishing are listed in sections 10–13.

---

## 1. Features actually implemented

### 1.1 Authorized website discovery and health scanning
- New bounded audit runner in `backend/app/services/website_audit.py`, executed through the scan queue in `website_health` mode (`POST /api/v1/code/repositories/{repository_id}/scans` with `mode=website_health`).
- Repository model and API now store and expose `website_url`, `website_authorized` and `last_website_scan_at` (`backend/app/db/models/code.py`, schemas, repository service). Registration and `PATCH /code/repositories/{id}` accept and update the website URL and explicit authorization flag. A website URL is rejected unless explicit authorization is recorded and the URL passes syntax/SSRF checks.
- The scan worker refuses to run a website audit if the repository has no website URL or is not authorized.
- Every request target, redirect hop, discovered same-host link and discovered same-host asset is validated through the shared SSRF protections (`app.core.ssrf.validate_outbound_url`): private, loopback, link-local and reserved destinations are rejected unless explicitly listed in `WEBSITE_SCAN_ALLOWED_HOSTS` (default empty). Redirects are followed manually; cross-host redirects are reported and never followed; request count, link count, asset count, response size and redirect depth are capped.
- New config settings: `website_scan_timeout_seconds = 8.0`, `website_scan_max_requests = 20`, `website_scan_user_agent = "AgentOps-WebsiteAudit/1.0"`, `website_scan_allowed_hosts = []`.
- Findings are derived only from observed HTTP responses or TLS handshakes, with evidence (status code, header name, measured duration, URL path), and are persisted through the existing scanner ingestion/redaction pipeline.
- Capabilities endpoint now exposes `website_scanning` and `website_scanning_note`; the note states the exact limits (bounded same-host HTTP probes only; no browser console errors, authenticated pages or unrestricted crawling).

### 1.2 Payment Reliability category (static checks)
- New analyzer `backend/app/scanners/payment_checks.py` (`SCANNER = "payment-reliability"`, `CATEGORY = "payment_reliability"`) with rules PAY-001 … PAY-010.
- New service `backend/app/services/payment_check_service.py` and endpoint `POST /api/v1/code/repositories/{repository_id}/payment-checks` (HTTP 201). It accepts source files supplied in the request, runs the static analyzer, persists findings (scrubbed and redacted), creates a scan job record (`payment_static`), records repository event `payment.checks_completed`, global audit `code.payment_checks_run`, and returns the findings, notice and limitations.
- Operator roles (`admin`, `engineer`) can run checks; the endpoint is org-scoped through the repository lookup.
- Capabilities endpoint now exposes `payment_checks` and `payment_checks_note`; the note states that this is deterministic static analysis over supplied files with no code execution and no provider contact.

### 1.3 AI root-cause analysis enhancements
- Investigation schema/model/API/UI now carry structured assessment fields: `affected_component`, `business_impact`, `recommended_remediation`, `validation_steps` (list), `auto_remediation_safe` and `requires_manual_investigation`.
- Deterministic assessment in `backend/app/services/code_finding_service.py` classifies high-risk domains (payment, authentication, database, infrastructure, security), flags insufficient evidence as requiring manual investigation, and disables automatic remediation where unsafe.
- Live LLM (Gemini/provider abstraction) investigations enforce these safety fields and continue to use the existing LLM usage/cost accounting (`llm_usage_records`, including `usage_status`).
- `backend/app/llm/prompts.py` and related provider/base changes were already in the working tree and were preserved.

### 1.4 Controlled agentic remediation workflow
- New endpoint `POST /api/v1/code/findings/{finding_id}/fix-proposals` (`FixProposalRequest` with optional `instructions`, `file_content`, `base_commit_sha`) backed by `CodeFindingService.generate_fix_proposal`.
- The workflow executes six recorded stages: **Scan → Analysis → Planning → Fix → Validation → Review**. Each stage writes both a repository event (`agent.<stage>`) and a global audit entry (`code.agent_stage`); proposals record `code.fix_proposal_generated` or `code.fix_proposal_blocked`.
- Deterministic safe fix strategies only:
  - `F401` → remove the flagged unused import line.
  - `eqeqeq` family → tighten `==`/`!=` to `===`/`!==` on the flagged line.
- Proposals are blocked with explicit reasons when:
  - stored evidence is insufficient (`manual_investigation_required`),
  - the finding is in a high-risk payment/auth/database/infrastructure/security domain (`high_risk_domain`),
  - no deterministic safe strategy exists (`not_auto_remediable`),
  - `file_content` was not supplied (`file_content_required`),
  - the flagged construct cannot be located unambiguously (`fix_generation_failed`).
- A successful proposal creates a draft patch (`generated_by="agent"`, `provider="deterministic"`, `risk_level=low`), runs the existing static diff validation, and leaves the patch **awaiting human review**. The agent cannot approve, merge or push its own change.
- No repository code is executed; no branch is modified; nothing is pushed; no pull request is created by the proposal step.
- Patch/PR lifecycle preserved and verified:
  - Approval requires a different operator than the patch author, a patch status of `awaiting_approval`, and validation status `passed` or `partial`.
  - For `partial` validation (sandbox absent), approval requires explicit `acknowledge_tests_not_run=true`.
  - Rejection and revalidation are audited (`code.patch_approved`, `code.patch_rejected`, `code.patch_revalidated`, `patch.validated`).
  - `POST /code/patches/{patch_id}/pull-request` is only allowed for an **approved** patch. It blocks with `github_not_configured` if the GitHub App/installation is missing, and with `fix_branch_not_pushed` if the fix branch is not on GitHub. AgentOps never pushes branches; a human must push the validated patch and retry with `head_branch_ready=true`.

### 1.5 Frontend product wiring
- `frontend/src/lib/codeTypes.ts`: optional capability flags/notes, repository website fields, patch validation-blocked fields, structured investigation fields and new Payment/FixProposal types.
- `frontend/src/lib/api.ts`: added `api.code.findings.fixProposal` and `api.code.payments.run`.
- `frontend/src/components/code.tsx`: `CapabilityStrip` conditionally shows website scanning and payment check capability cards.
- `frontend/src/pages/CodeRepositoriesPage.tsx`: website URL + authorization checkbox on repository registration and website indicator in the list.
- `frontend/src/pages/CodeScansPage.tsx`: third scan mode “Authorized website audit” with authorization/readiness gating and explanatory copy.
- `frontend/src/pages/CodeRepositoryDetailPage.tsx`: website tags/link, “Audit website” action, “Website & payment reliability” overview card, website fields in config modal, and a new “Payment checks” tab (multi-file path/content editor, local file loader, run button, results/limitations/findings links).
- `frontend/src/pages/CodeFindingDetailPage.tsx`: “Generate safe fix” action and modal (file content/commit/instructions, backend block reasons surfaced), structured investigation fields rendered with `manual investigation required` / `auto-remediation safe` tags, patch list shows `tests blocked`.
- `frontend/src/pages/CodePatchDetailPage.tsx`: validation-blocked tag and amber BLOCKED banner explaining that sandbox tests could not run while static checks did; corrected outdated copy about deterministic diff generation.
- `frontend/src/pages/CodeInvestigationsPage.tsx`: investigation safety tags, fix list blocked tag, updated empty-state copy.
- Existing dark navy/cyan design system, navigation contract and all existing tests were preserved.

### 1.6 Migrations (new, additive)
- `backend/migrations/versions/c4d9e7a21f05_add_created_at_indexes.py`
- `backend/migrations/versions/d7f2a9c4b1e6_add_llm_usage_status.py`
- `backend/migrations/versions/f3a1c8d5e2b7_add_website_scanning_and_investigation_fields.py`

---

## 2. Features already present and reused

- FastAPI app structure, JWT auth, RBAC (`viewer`/`engineer`/`admin`), org-scoped repositories and org-isolation test suite.
- Existing scanner registry/infrastructure (Ruff, Bandit, ESLint, npm audit, secret rules, OWASP-style checks), normalization, deduplication and redaction pipeline.
- Scan queue, scan worker loop, scan execution modes (`sandbox`, `demo_fixture`) and fail-closed behavior; sandbox runner is opt-in and disabled by default.
- Existing patch proposal, static diff validation, approval/rejection, audit trail and GitHub pull-request record workflow; GitHub App integration with webhook signature validation and delivery deduplication.
- LLM provider abstraction (Gemini/OpenAI/mock/Ollama), investigation agent workflow/Prompts, LLM usage and cost accounting.
- Health endpoints `/health`, `/api/v1/health`, `/api/v1/health/ready`; production runtime validation (refuses SQLite/weak secret/missing LLM key in production).
- Frontend Vite/React/TanStack Query app, enterprise shell/navigation, existing pages and tests (40 tests passed unchanged).
- Existing deployment files: `render.yaml` (backend + free Postgres blueprint, no worker), `frontend/vercel.json` (SPA rewrites, security headers, CSP `connect-src` for the Render API), Docker entrypoint auto-running `alembic upgrade head`.

---

## 3. Website scan categories supported

Implemented in `website_audit.py` and exposed with evidence-backed findings (execution categories in code: `availability`, `security_headers`, `tls`, `links`, `api`, `frontend`, `performance`, `deployment`):

| Category | What is actually checked / supported |
|---|---|
| HTTP/HTTPS availability & status codes | Reachability of the authorized URL, final status code, server-error/client-error responses (`WEBSITE-UNAVAILABLE`, `WEBSITE-SERVER-ERROR`, `WEBSITE-CLIENT-ERROR`), plain-HTTP detection (`WEBSITE-NO-HTTPS`). |
| Redirects | Manual hop-by-hop validation; too many redirects (`WEBSITE-REDIRECT-LOOP`), redirect to SSRF-blocked destination (`WEBSITE-REDIRECT-BLOCKED`), offsite redirect reported and not followed (`WEBSITE-REDIRECT-OFFSITE`). |
| TLS configuration | TLS handshake/verification; invalid/expired certificate or verification failure (`WEBSITE-TLS-INVALID`), weak protocol detection, certificate-expiry warning; failures recorded as findings rather than ignored. |
| Security headers | Presence/quality of CSP (`WEBSITE-MISSING-CSP`, `WEBSITE-WEAK-CSP`), `X-Content-Type-Options` (`WEBSITE-MISSING-NOSNIFF`), frame protection (`WEBSITE-MISSING-FRAME-OPTIONS`), `Referrer-Policy`, HSTS and cookie flags (`WEBSITE-COOKIE-FLAGS`). |
| Public routes and broken links | Discovers same-host links/assets from returned HTML only, bounded by request/link/asset caps; broken links/assets and missing routes are reported. No form submission, no crawling off-host or unrestricted domains. |
| API endpoint availability / unexpected responses | Probes same-host discovered API paths/typical API endpoints within the request cap and records status/response evidence; unexpected server/client errors are flagged. Limited to same-host bounded probes. |
| Deployment and configuration problems | Debug/error page markers (stack traces, SQL errors, framework error pages), missing HTTPS/HSTS, server errors and related observable deployment/config signals. |
| Performance and reliability | Measured request duration for slow responses, large asset byte-size observations, response failures; all findings cite measured HTTP data. No invented measurements. |
| Frontend browser console errors | **Unsupported**: no browser runner exists in the scan worker. The result explicitly records `browser_console: { supported: false, reason: "No browser runner is available in the scan worker." }` and the notice states console errors were not collected. |
| Authenticated pages | **Unsupported**: audit is unauthenticated public probing only. |
| Scope/SSRF enforcement | Every target/redirect/discovered URL validated; private/loopback/link-local/reserved IPs blocked unless allow-listed; DNS resolution checked at scan time; request/timeout/byte/depth limits enforced. |

---

## 4. Agent workflow and human approval behavior

**Workflow stages** (via `POST /api/v1/code/findings/{id}/fix-proposals`; every stage audited):

1. **Scan Agent** — reads stored evidence from the finding's scanner output; executes no repository code.
2. **Analysis Agent** — builds deterministic root-cause assessment, confidence, manual-investigation flag and auto-remediation safety flag.
3. **Planning Agent** — blocks unsafe/unsupported cases (`manual_investigation_required`, `high_risk_domain`, `not_auto_remediable`), otherwise selects a deterministic strategy (`remove_unused_import` for F401 or `strict_equality` for `eqeqeq`).
4. **Fix Agent** — requires engineer-supplied `file_content`, generates a single-file unified diff without executing anything; blocks with `fix_generation_failed` if the flagged construct cannot be found unambiguously.
5. **Validation Agent** — runs existing static diff validation. Repository tests are **BLOCKED** (`validation_blocked=true`, `tests_status=blocked`, reason `sandbox_not_configured`) when no isolated sandbox runner is configured; success is never faked.
6. **Review Agent** — records `awaiting_human_review`; the agent cannot approve its own change.

**Human approval rules:**
- Patch author cannot approve their own patch; a second engineer or admin must decide.
- Only patches in `awaiting_approval` with validation `passed` or `partial` can be approved; `partial` requires explicit `acknowledge_tests_not_run=true`.
- Approval and rejection are persisted as immutable approval records and written to both finding events and audit logs.
- High-risk database, authentication, payment and infrastructure changes are never auto-applied or auto-proposed.
- Pull request creation is allowed only after approval, only with configured GitHub App/installation, and only when the fix branch has been pushed manually (`head_branch_ready=true`); otherwise the record is `blocked` with the exact reason and remains retryable. Blocked/failed records never fabricate GitHub identifiers.

---

## 5. Payment checks and limitations

**Rules implemented (static heuristics on caller-supplied source files):**

| Rule | Detection | Severity |
|---|---|---|
| PAY-001 | Live payment secret literal committed (Stripe live secret/webhook signing secret, Razorpay key secret) | critical |
| PAY-002 | Hardcoded test-mode secret key, or mode-specific publishable/key identifier | medium / low |
| PAY-003 | Payment webhook handler with no recognizable signature verification call in the file | high |
| PAY-004 | Webhook signature compared with `==`/`===` instead of constant-time comparison/SDK helper | medium |
| PAY-005 | Payment amount/price/total appears to be read from client request input | high |
| PAY-006 | Payment/order create/capture call without idempotency key in the file | medium |
| PAY-007 | Payment/order success status appears derived from client request input | high |
| PAY-008 | Logging call in payment-related file references sensitive payment data/raw payload | medium |
| PAY-009 | Payment SDK client initialized without timeout/retry configuration in the file | low |
| PAY-010 | Payment/order status directly assigned a terminal state without visible transition guard | medium |

**Safeguards:** no real payments, refunds, provider API calls or customer data; no provider is contacted; no repository code is executed; no files written to disk; secret literals are scrubbed in `scrub_payment_secrets` before being returned and redacted again at ingestion; each finding describes its own limitation and confidence.

**Limitations (returned in the API response `notice` and `limitations`):**
- Pattern analysis over the source files supplied in the request, not an automatic full-repository clone; coverage is only as complete as the files provided.
- Heuristic rules can produce false positives and false negatives; e.g. webhook verification or idempotency may live in shared middleware/helpers outside the supplied file.
- Payment provider dashboards, account settings, webhook endpoint configuration and live/test environment secrets are not inspected.
- No dynamic/runtime payment testing, no actual payment initiation, no signature computation tests.
- Findings are stored against the repository for workflow continuity but the analyzer itself does not mutate payment logic.

---

## 6. Tests with actual pass/fail counts

All commands were run locally on 2026-12-16 against the current working tree.

### Backend
- **Full pytest suite:** `backend/.venv/Scripts/python.exe -m pytest` → exit code 0. **356 passed, 1 skipped (357 total)**. (Output summary line was suppressed because `pyproject.toml` already sets `addopts = "-q"` and `-q` was also passed; counts come from the progress output: 356 `.` and 1 `s`.)
- **New feature tests re-run explicitly:** `pytest tests/test_website_scanning.py tests/test_payment_checks.py tests/test_remediation.py -o addopts="" -q` → **19 passed, 18 warnings in 11.14s**:
  - `test_website_scanning.py`: 7 passed (URL safety/SSRF, authorization required, evidence-backed scan, offsite redirect blocked, private resolution/unapproved target rejection, missing-URL module blocked, TLS verification failure finding).
  - `test_payment_checks.py`: 5 passed (rule coverage + secret scrubbing, safe code produces no findings, endpoint persists scrubbed findings, capabilities honesty, org scoping).
  - `test_remediation.py`: 7 passed (structured assessment, insufficient evidence/high-risk flags, live-provider safety + usage accounting, F401 fix proposal + stages, loose-equality fix, blocked high-risk/unsupported/incomplete requests, operator-only + org scoping).
- **Ruff:** `ruff check app tests` → **All checks passed!**
- **Migration validation:**
  - `alembic heads` → `f3a1c8d5e2b7 (head)` (single head).
  - On a throwaway SQLite database (`DATABASE_URL=sqlite:///./.migration_check.db`, file deleted afterwards): `alembic upgrade head` succeeded, `alembic current` → `f3a1c8d5e2b7 (head)`, `alembic check` → **No new upgrade operations detected.**
  - Local development database `backend/agentops.db` remains at `a3f8c1d92e47` (three migrations behind) and was **intentionally not upgraded**. `alembic check` against it reports “Target database is not up to date.”

### Frontend
- **TypeScript:** `npx tsc -b --force` → exit code 0, no errors.
- **Tests:** `npm test -- --reporter=basic` → **7 test files passed, 40 tests passed** (baseline retained).
- **Production build:** `npm run build` → success. Output: `dist/index.html` 1.16 kB, CSS 38.63 kB, `query` chunk 42.09 kB, `react` chunk 164.59 kB, `index` chunk 411.25 kB, `charts` chunk 424.76 kB. No build failure; no chunk exceeded Vite's 500 kB warning threshold.

### Integration coverage and honesty notes
- Backend API integration tests use FastAPI `TestClient` with the project's SQLite test database; external website HTTP/TLS and GitHub calls are mocked/monkeypatched in tests because live external targets/credentials were not used. Website registration, authorized scan, findings persistence, payment checks persistence, AI investigation safety/usage, fix proposal stages, validation `BLOCKED` result and approval rules are covered by automated tests.
- Production health checks (section 9) were real read-only network requests.
- No live GitHub pull request was created (requires GitHub App credentials, installation and a manually pushed fix branch); PR creation/blocking behavior is covered by existing/new tests only.
- Browser-based end-to-end tests were not run; no browser runner exists in the scan worker.

---

## 7. Security findings and unresolved risks

### Verified protections
- Website audit enforces SSRF validation on every URL/redirect/discovered link, blocks private/loopback/link-local/reserved addresses by default, rejects cross-host redirects, bounds requests/bytes/depth, and requires explicit repository authorization.
- Payment checks never execute repository code, never contact providers, never initiate payments, and scrub/redact secret-like literals before storage.
- Fix proposal workflow is operator-only, org-scoped, deterministic, never executes code, never pushes branches, blocks high-risk domains, and requires human approval with author-self-approval prevention.
- `/api/v1/code/capabilities` returned HTTP 401 unauthenticated in production (auth enforced); `/openapi.json` returns HTTP 404 (not exposed).
- No secrets, environment variables, tokens or credentials were printed or modified during this work.

### Unresolved risks / limitations
1. **No isolated sandbox runner is configured by default** (`sandbox_execution_enabled=False`). Repository tests cannot execute, so patch validation is honestly `partial` with test status `BLOCKED`; approval requires explicit acknowledgement. Static checks still run.
2. **Production blueprint has no background worker.** `render.yaml` declares only the web service and database; free Render has no worker plan. Code Intelligence scan jobs (including `website_health` audits) stay queued in production until a worker process is deployed, so authorized website scans will not execute on the current Render free deployment without adding a worker.
3. **Production database head and backup cannot be verified from the repository or public endpoints.** `render.yaml` documents the free Postgres plan as having **no backups** and expiring 30 days after creation. The backend container entrypoint runs `alembic upgrade head` automatically on every start/deploy, so deploying the new backend will attempt migrations immediately. Running these additive migrations without first verifying the actual production revision and taking an exportable backup is unsafe; this is a hard blocker.
4. **Production currently serves older code**; all new local changes are uncommitted/unpushed. Production environment values (CORS origins, `FRONTEND_ORIGIN`, Vercel `VITE_API_BASE_URL`, GitHub callback/webhook URLs, GitHub App private key/webhook secret, sandbox settings) cannot be read back/verified without dashboard access (and must not be printed).
5. **GitHub PR creation is not live-verified.** It requires a configured GitHub App + installation, an approved patch, a manually pushed fix branch and retry with `head_branch_ready=true`; none of these credentials/branches were exercised here.
6. **Website audit coverage limits:** no browser console errors (no browser runner), no authenticated pages, no unrestricted crawling, bounded same-host discovery; disabled/dead links beyond caps are not checked.
7. **Payment checks limits:** static regex heuristics only; supplied files only; provider dashboards/webhook settings/timeout wrappers outside the file are not inspected; false positives/negatives possible.
8. **Render free-tier limits observed:** initial request to backend `/health` timed out at 45 s (cold start); later requests succeeded. Free service sleeps after idle; one instance; `RATE_LIMIT_BACKEND=memory` only valid for a single instance; ephemeral disk and `CODE_ARTIFACT_DIR=""` disable artifact storage; free Postgres has no backups.
9. **Existing pre-existing working-tree changes** (including staged `README.md` and `docs/RENDER_DEPLOYMENT.md`, LLM/provider/audit changes and untracked docs/tests) were preserved untouched; they need review before release.

---

## 8. Git branch and commit information

- Current branch: `clean-main`
- Current HEAD: `5088c1bccbdc425ead9318089e29d7bdb40f71fc` — `fix: harden GitHub webhook verification and add audit docs`
- Remote tracking: `origin/main` and `origin/HEAD` also point at `5088c1b`; no commits or pushes were made during this task.
- Working tree state (all preserved; none reset/cleaned/stashed/discarded):
  - Staged pre-existing user changes: `README.md`, `docs/RENDER_DEPLOYMENT.md`.
  - Modified files include (pre-existing and/or part of this work): `backend/app/agents/orchestrator.py`, `backend/app/api/v1/endpoints/code_intelligence.py`, `backend/app/core/config.py`, `backend/app/core/ssrf.py`, `backend/app/db/models/audit.py`, `backend/app/db/models/code.py`, `backend/app/db/models/enums.py`, `backend/app/llm/*` (`base.py`, `client.py`, `gemini.py`, `mock.py`, `ollama.py`, `openai_provider.py`), `backend/app/repositories/audit.py`, `backend/app/schemas/*` (`agent.py`, `audit.py`, `code_intelligence.py`, `dashboard.py`), `backend/app/services/*` (`analytics_service.py`, `audit_query_service.py`, `code_capabilities.py`, `code_finding_service.py`, `code_repository_service.py`, `github_service.py`, `investigation_service.py`, `patch_validation.py`, `report_service.py`, `scan_execution.py`, `scan_queue.py`), `backend/app/worker/scan_worker.py`, `backend/tests/test_audit.py`, `backend/tests/test_gemini_provider.py`, `backend/tests/test_llm_providers.py`, and frontend files `components/code.tsx`, `lib/api.ts`, `lib/codeTypes.ts`, `lib/format.ts`, `lib/types.ts`, pages `AuditPage.tsx`, `CodeFindingDetailPage.tsx`, `CodeGithubPage.tsx`, `CodeInvestigationsPage.tsx`, `CodePatchDetailPage.tsx`, `CodeRepositoriesPage.tsx`, `CodeRepositoryDetailPage.tsx`, `CodeScansPage.tsx`, `InvestigationDetailPage.tsx`, `dashboard/AdminHome.tsx`, `dashboard/EngineerHome.tsx`, `src/test/api.test.ts`.
  - Untracked new implementation/test files from this work: `backend/app/scanners/payment_checks.py`, `backend/app/services/payment_check_service.py`, `backend/app/services/website_audit.py`, `backend/migrations/versions/c4d9e7a21f05_add_created_at_indexes.py`, `backend/migrations/versions/d7f2a9c4b1e6_add_llm_usage_status.py`, `backend/migrations/versions/f3a1c8d5e2b7_add_website_scanning_and_investigation_fields.py`, `backend/tests/test_payment_checks.py`, `backend/tests/test_remediation.py`, `backend/tests/test_website_scanning.py`, `docs/AGENTOPS_RELEASE_REPORT.md`.
  - Other pre-existing untracked files preserved: `backend/tests/github_test_utils.py`, `backend/tests/test_ai_workflow_integration.py`, `backend/tests/test_github_pull_requests.py`, `backend/tests/test_github_push_events.py`, `backend/tests/test_github_repository_sync.py`, `frontend/src/test/codeGithubPage.test.tsx`, `frontend/src/test/costAccounting.test.tsx`, `docs/FREE_TIER_COST_ESTIMATE.md`, `docs/GITHUB_ACTIONS_FEASIBILITY.md`, `docs/GITHUB_ACTIONS_SECURITY_REVIEW.md`, `docs/GITHUB_INTEGRATION_VERIFICATION.md`, `docs/PHASE_2_IMPLEMENTATION_REPORT.md`, `docs/PHASE_2_VERIFICATION_REPORT.md`, `docs/PRODUCTION_READINESS_GAPS.md`.
- Release change set to review before committing: backend website/payment/remediation/frontend changes plus the three new migrations, their tests, frontend wiring files, and this report. Conventional commit suggestion: `feat: add authorized website audit, payment reliability checks and safe remediation workflow` (reference relevant issue if applicable).

---

## 9. Production frontend/backend health results

Read-only checks performed 2026-12-16 against currently deployed production:

| Check | Result |
|---|---|
| `GET https://agentops-intelligence.vercel.app/` | HTTP 200, response length 1139 bytes (production SPA served). |
| `GET https://agentops-intelligence-api.onrender.com/health` | First request timed out after 45 s (Render free-tier cold start). Retry: HTTP 200 `{"status":"ok","service":"AgentOps Intelligence","version":"0.1.0"}`. |
| `GET https://agentops-intelligence-api.onrender.com/api/v1/health` | HTTP 200 `{"status":"ok","timestamp":"2026-12-16T06:12:47.905992Z"}`. |
| `GET https://agentops-intelligence-api.onrender.com/api/v1/health/ready` | HTTP 200, `environment: "production"`, `uptime_seconds: 7.346`; components: `database` status `ok` (latency 12.28 ms), `llm` status `ok` (`Provider: gemini, model: gemini-3.8-flash`). |
| `GET https://agentops-intelligence-api.onrender.com/api/v1/code/capabilities` | HTTP 401 unauthorized (no auth token sent; protected route behaves as designed). |
| `GET https://agentops-intelligence-api.onrender.com/openapi.json` | HTTP 404 (API schema not exposed). |

These results confirm the **currently deployed** frontend/backend/DB/LLM are reachable and healthy; they do **not** include the uncommitted local changes described in this report.

---

## 10. Deployment status

- **Not deployed.** No commit, push, production config change, production secret change, production admin reset, production migration or redeploy was performed.
- Production is serving the previously deployed revision of `clean-main` (`5088c1b`); the new features are only in the local working tree.
- No paid services or domains were created; free-tier deployment preserved.
- Deployment impact when approved:
  - Backend (Render Docker) automatically runs `alembic upgrade head` in `backend/docker-entrypoint.sh` on start; pending migrations will apply during deploy.
  - `render.yaml` has no background worker, so queued Code Intelligence scans (including website audits) will not execute in production unless a worker is also operated.
  - Frontend (Vercel) needs a rebuild/redeploy to pick up the new pages/API calls; `frontend/vercel.json` CSP `connect-src` is already pinned to `https://agentops-intelligence-api.onrender.com`; Vercel `VITE_API_BASE_URL` must point to that API (verify in dashboard).
  - Free Postgres expires 30 days after creation and has no managed backups per `render.yaml` comment; export/backup is required before migration.
- Rollback plan: promote/roll back to the previous successful Render deploy and previous Vercel deployment. The three migrations are additive and each defines a `downgrade()` (drop added indexes/column/columns), so schema rollback is possible only after a verified backup and only if no new data depends on them; if migration or startup fails, restore the pre-deploy database export. Never run destructive downgrade without a verified backup.

---

## 11. Database migration status

- Local Alembic head: `f3a1c8d5e2b7`.
- Migration chain (from current base `a3f8c1d92e47`):
  1. `c4d9e7a21f05_add_created_at_indexes.py` — creates missing `created_at` indexes on `github_install_states`, `organization_invites`, `code_artifacts` (closes autogenerate drift). Downgrade drops those indexes.
  2. `d7f2a9c4b1e6_add_llm_usage_status.py` — adds nullable `llm_usage_records.usage_status` (`String(24)`). Additive; existing rows preserved. Downgrade drops the column.
  3. `f3a1c8d5e2b7_add_website_scanning_and_investigation_fields.py` — adds to `repositories`: `website_url` (`String(2048)`, nullable), `website_authorized` (boolean, non-null, server default false), `last_website_scan_at` (timezone-aware datetime, nullable); and to `code_investigations`: `affected_component` (Text, non-null, server default `''`), `business_impact` (Text, non-null, server default `''`), `recommended_remediation` (Text, non-null, server default `''`), `validation_steps` (JSON, nullable), `auto_remediation_safe` (boolean, non-null, server default false), `requires_manual_investigation` (boolean, non-null, server default false). Downgrade drops these added columns.
- Safety: upgrade path is additive/non-destructive (no table drops, no column drops, no data deletes; server defaults backfill existing rows). Validated on a fresh throwaway SQLite database: `alembic upgrade head` succeeded and `alembic check` reported no pending operations; temp DB deleted.
- Local dev database `backend/agentops.db` is at revision `a3f8c1d92e47` (three migrations behind) and was intentionally left unchanged.
- **Production database:** actual database type/revision and backup availability **not verified** (no production DB credentials/dashboard access). `render.yaml` configures Render managed PostgreSQL (free plan) and documents no backups + 30-day expiry. **Blocker:** do not apply production migrations until the production DB revision is checked and a recoverable backup/export exists.

---

## 12. Remaining blockers

1. **Production migration safety gate:** production DB head/revision and backup/export cannot be verified here; Render free Postgres has no managed backups. Because the backend entrypoint auto-runs `alembic upgrade head`, deploying without this check risks production data. Exact blocker: no production DB access/backup verification; must be done by the account owner in Render/dashboard or with an authorized `DATABASE_URL` session.
2. **Release not committed/pushed:** all new work is uncommitted in `clean-main` working tree; production still runs old code. Commit, push and deploy require user review/approval per release rules.
3. **No production worker for queued scans:** current free Render blueprint runs no scan worker; website audits (and other queued Code Intelligence scan modes that rely on the queue) remain queued in production. A worker host/process is required to make production website scanning execute end-to-end.
4. **Sandbox runner not provisioned:** test execution for patch validation is BLOCKED/partial by design; if real repository test runs are required, an isolated sandbox runner must be configured with sandbox env vars. Until then, human approval must explicitly acknowledge tests not run.
5. **GitHub App/PR path not live-verified:** need configured GitHub App credentials/installation, correct callback/webhook URLs in the GitHub App and Render env, and a manually pushed fix branch to retry PR creation with `head_branch_ready=true`. AgentOps never pushes branches.
6. **Production environment/CORS/frontend API base/GitHub URLs not verifiable without dashboard access:** must confirm exact `FRONTEND_ORIGIN`, `CORS_ORIGINS` (JSON array), `VITE_API_BASE_URL`, CSP `connect-src`, and GitHub callback/webhook URLs without printing secrets.
7. **Feature limitations (by design, not blockers to release):** browser console errors unsupported; no authenticated website pages; bounded same-host discovery; payment checks static heuristics on supplied files only; no provider dashboard/runtime checks.
8. **Free-tier operational limits:** Render cold starts (observed 45 s timeout then recovery), idle sleep, single instance with in-memory rate limiting, ephemeral filesystem (`CODE_ARTIFACT_DIR=""` disables artifact storage), free Postgres no backups/30-day expiry.

---

## 13. Exact manual steps you must perform

1. **Review and commit the release change set** (do not force-push or discard pre-existing work). Confirm `git status` matches section 8 and decide whether pre-existing staged `README.md` and `docs/RENDER_DEPLOYMENT.md` belong in the same release. Commit with a conventional message and push a branch/PR to `https://github.com/VenkatDev-21/AgentOPS`; merge only after review.
2. **Verify production database and take a backup before any deploy/migration** (required because deploying the backend auto-runs `alembic upgrade head`):
   - Open Render dashboard → `agentops-db` (or the actual production Postgres). Confirm engine is PostgreSQL and capture the current connection host/port/db (never paste secrets into chat/repo).
   - Using an authorized local shell with production `DATABASE_URL` exported only in that session (or Render's export mechanism), run read-only `alembic current` from `backend/` to record the production revision. Confirm it is compatible with `a3f8c1d92e47 → c4d9e7a21f05 → d7f2a9c4b1e6 → f3a1c8d5e2b7` (expected predecessor `a3f8c1d92e47`; if production is at another revision, stop and reconcile migration order).
   - Take a recoverable backup/export, e.g. `pg_dump --format=custom --no-owner --file=agentops_pre_release.dump "$DATABASE_URL"` (or Render-supported export). Store it somewhere recoverable outside the ephemeral service. Render free Postgres has no managed backups and expires 30 days after creation; if the instance is near expiry, plan a replacement before migrating and note the export is your only rollback point.
3. **Verify/fill Render backend environment variables** (Dashboard → service `agentops-intelligence-api` → Environment; do not share values):
   - Keep `APP_ENV=production`, `DEBUG=false`, generated `SECRET_KEY`, Postgres `DATABASE_URL`, `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.8-flash`, `LLM_API_KEY`, `ALLOW_PUBLIC_REGISTRATION=false`, `RATE_LIMIT_BACKEND=memory`, `CODE_ARTIFACT_DIR=""`.
   - Set `FRONTEND_ORIGIN` to the exact Vercel production origin (e.g. `https://agentops-intelligence.vercel.app`, no trailing slash/wildcard) and `CORS_ORIGINS` as a JSON array containing that exact origin (e.g. `["https://agentops-intelligence.vercel.app"]`). Both must match the actual browser origin or the SPA will fail CORS.
   - Confirm GitHub App variables are set if PR workflow is wanted (`GITHUB_APP_ID`, private key, webhook secret, client id/secret as required by the app config) and that GitHub App callback/webhook URLs point to `https://agentops-intelligence-api.onrender.com/api/v1/...` per the existing GitHub setup docs. Do not request/expand GitHub permissions unless you decide it is needed and can explain why.
   - Confirm bootstrap admin credentials are either already used and removed, or handled without resetting the existing production admin.
4. **Deploy backend with migration application:** push/merge the release commit so Render rebuilds `agentops-intelligence-api`. Watch the deploy log for `Applying database migrations...` and `alembic upgrade head` succeeding, then Uvicorn startup. If migration/startup fails, roll back to the previous Render deploy and, only if schema changed partially, restore the pre-release dump; do not repeatedly restart against an unverified database.
5. **Deploy frontend on Vercel:** ensure the Vercel project root is `frontend/`, build command `npm run build`, output `dist`, and `VITE_API_BASE_URL` points to `https://agentops-intelligence-api.onrender.com/api/v1` (or the intended API base). Trigger a redeploy after the backend is healthy so `frontend/vercel.json` rewrites and CSP `connect-src` match the API hostname. If the API hostname changes, update both `VITE_API_BASE_URL` and `frontend/vercel.json` CSP.
6. **Enable real scan execution in production:** the free Render blueprint has no background worker, so queued scans will not run by themselves. To make authorized website audits and queued code scans execute, deploy `python -m app.worker.scan_worker --interval 2` somewhere that can reach the same production database (and artifact storage if desired), using the same `DATABASE_URL` and non-production seed rules; ensure only one effective worker processes jobs and that `CODE_ARTIFACT_DIR`/storage is configured if artifacts are needed. Do not upgrade to a paid plan unless you explicitly choose to; alternatively treat queued scan modes as unavailable on the free demo deployment and rely on synchronous payment checks/fix proposals/health checks.
7. **Optional: provision an isolated sandbox runner** if you want real repository test execution during validation. Configure the existing sandbox settings (`SANDBOX_EXECUTION_ENABLED`, runner URL, token, and any network isolation required by `docs/SANDBOX_SECURITY.md`). Without it, leave sandbox disabled; validations will honestly report `BLOCKED` tests and approvals require `acknowledge_tests_not_run=true`.
8. **Configure GitHub PR workflow if desired:** install/authorize the GitHub App on the target repository, verify webhook deliveries succeed at the production webhook URL, approve a validated patch in the UI/API, manually push the patch to the generated fix branch in the repo (AgentOps does not push branches), then request the pull request with `head_branch_ready=true` and verify PR status/number/URL is recorded.
9. **Post-deploy smoke test in production (read-only then safe actions):**
   - Check `GET /health`, `/api/v1/health/ready` (DB + Gemini ok) and frontend load.
   - Log in with an existing admin; create a repository with an authorized website URL (use a domain you own/are authorized to test), run the authorized website audit (requires worker), confirm evidence-backed findings persist.
   - Run Payment checks on a representative source file (no real secrets/customer data); verify scrubbed findings and limitations display.
   - Open a finding, run AI investigation / generate a safe fix, review validation status (`BLOCKED`/partial if no sandbox), approve/reject with a second operator, and inspect audit trail entries for each stage.
   - Confirm protected endpoints reject unauthenticated requests and production does not show demo accounts.
10. **If rollback is needed:** redeploy the previous Render and Vercel deployments first; if database rollback is required, restore the pre-release backup/export (or, only with a verified backup and explicit decision, run Alembic downgrade for `f3a1c8d5e2b7` → `d7f2a9c4b1e6` → `c4d9e7a21f05` knowing downgrade drops the added columns/indexes). Never force-push or discard user changes.
