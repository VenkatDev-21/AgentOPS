# AgentOPS — Production Release Checklist

> **HISTORICAL SNAPSHOT (2026-12-17).** This release checklist was produced before the
> cleanup that removed the legacy operational incident product, the `viewer` role, the
> payment-reliability checks, the GuardKnight demo content and standalone reporting. It is
> kept as a record of that verification run only; do not treat its removed-feature entries
> or test/route counts as current. See `README.md` for the current product surface.

Readiness audit for using AgentOPS as an **AI-powered Cybersecurity and Application
Quality Analyst** for websites and applications built by our team.

This document is **audit-only**. It records what exists in the current working
tree, what is verified by tests, what is blocked by configuration or
infrastructure, and the exact steps an operator must approve before any
production change. No production database was modified, no credential was
changed, and nothing was committed, pushed or deployed to produce it.

- Audit date: 2026-12-17 (local E2E evidence captured 2026-12-16 UTC; guided
  UI-driven workflow verified 2026-12-17 UTC)
- Branch: `clean-main`
- HEAD: `5088c1bccbdc425ead9318089e29d7bdb40f71fc`
- Working tree: **2 staged, 55 modified, 37 untracked** files — all preserved,
  nothing reset/stashed/cleaned. No commit, push, deploy, production migration,
  credential change or sandbox enablement was performed.

---

## 0. Test results (actual, run this session)

| Suite | Command | Result |
| --- | --- | --- |
| Local end-to-end audit (earlier) | `.venv\Scripts\python.exe ..\.audit\live_e2e\run_live_e2e.py` | **PASS — 652 checks, 0 failed** (exit 0) |
| Backend full | `.venv\Scripts\python.exe -m pytest` | **365 passed, 1 skipped** (366 collected; opt-in live OpenAI smoke test skipped), exit 0 |
| Backend focused workflow tests | `backend/tests/test_audit_workflow.py` (included above) | **9 passed** |
| Lint | `.venv\Scripts\python.exe -m ruff check app tests` | **All checks passed** |
| Frontend unit | `npm test` (`vitest run`) | **44 passed** (8 files), exit 0 — includes new `codeAuditReport.test.tsx` (4 tests) |
| Frontend typecheck | `npx tsc --noEmit -p tsconfig.json` | **exit 0** |
| Frontend build | `npm run build` | **exit 0**, dist built (Vite chunk-size warning only) |
| Local UI workflow (browser, read-only) | guided workflow against running app + copied GuardKnight evidence DB | **PASS — 8/8 steps**, 0 console/network errors (§0.2) |

The backend/frontend suites exercise mocked HTTP for GitHub/Gemini and fixture
data for website/payment. The local E2E harness adds the real-network half
locally (see §0.1), and the guided UI-driven workflow verification (see §0.2)
ran the real local API/worker/frontend against the preserved GuardKnight
evidence. **No live GitHub App installation, paid sandbox runner, or live
Gemini/LLM call** was used; those remain "implemented but not live-verified".

### 0.1 Local end-to-end audit — what the passing harness proved

Harness: `.audit/live_e2e/run_live_e2e.py` (gitignored) with
`controlled_site.py` (controlled loopback website), `controlled_repo/` and
`add_synthetic_finding.py`. It boots the real API on a fresh SQLite DB with
`LLM_PROVIDER=mock`, `SANDBOX_EXECUTION_ENABLED=false`,
`CODE_DEMO_SCANS_ENABLED=true`, `WEBSITE_SCAN_ALLOWED_HOSTS=["127.0.0.1"]`,
serves the controlled site on `http://127.0.0.1:53077/`, and runs the real
worker (`python -m app.worker.scan_worker --once`) as a subprocess. Evidence:
`.audit/live_e2e/evidence.txt`, `results.json`, `findings_table.md`.

Proven in that run (652 assertions, 0 failed):

- **Auth / RBAC**: admin/engineer/viewer seeded; wrong password 401 with
  `request_id` envelope; unauthenticated 401; viewer blocked from admin
  settings, scan triggers and repository registration; engineer blocked from
  repository registration.
- **Capabilities honesty**: `sandbox_execution=false` with an explicit
  `sandbox_reason`; demo scans on; GitHub not configured (missing settings
  listed); PRs unavailable with a reason; AI investigation unavailable under
  `mock` with a note; website scanning and payment checks available with scope
  notes; every catalog scanner reported `available=false` (no runner);
  browser console capture reported `supported=false` with a reason.
- **Queue + worker**: a `sandbox` scan is blocked immediately with an explicit
  missing-runner error, no findings, no executions and no success summary; a
  website audit queues and stays `queued` until the worker claims it; a repeat
  request is deduplicated to the same job; the worker's final stdout line is
  `Scan job <id>: succeeded` (idle: `No queued scan jobs.`).
- **Real website audit** (10 bounded requests in fixed order; 6 discovered
  links + 3 assets checked; form observed but never submitted; no cross-host
  redirects; nothing skipped in budget): 15 evidence-backed findings —
  `WEBSITE-MISSING-CSP`, `WEBSITE-MISSING-NOSNIFF`,
  `WEBSITE-MISSING-FRAME-OPTIONS`, `WEBSITE-MISSING-REFERRER-POLICY`,
  `WEBSITE-COOKIE-FLAGS`, `WEBSITE-NO-HTTPS`, `WEBSITE-SLOW-RESPONSE`,
  `WEBSITE-BROKEN-LINK`, `WEBSITE-API-UNEXPECTED`,
  `WEBSITE-API-HTML-RESPONSE`, `WEBSITE-ASSET-NO-CACHE`,
  `WEBSITE-ASSET-FAILED`, `WEBSITE-SERVER-VERSION`, `WEBSITE-POWERED-BY`,
  `WEBSITE-DEBUG-ERROR-DISCLOSURE`. Rescan updated the same 15 findings in place
  (2 occurrences each, both scan jobs referenced), requested the same paths and
  created no duplicates; the repository records `last_website_scan_at`.
- **Demo fixture scans** (labelled, zero duration, clean exit, no scanner
  version): backend repo → 6 findings (ruff `F401`, `E501`, `F841`, `B008`;
  bandit `B105`, `B608`, with the `B105` secret redacted); frontend repo →
  5 findings (eslint `no-unused-vars`, `eqeqeq`,
  `@typescript-eslint/no-explicit-any`; npm-audit ×2). Demo fixtures are
  refused on non-demo repositories.
- **Payment checks** (4 supplied files → 11 findings, deterministic order):
  one critical (`PAY-001`), `PAY-002` webhook finding classified, notice and
  4 limitations returned verbatim. The submitted source really contained
  `sk_live_...` / `pk_test_...` literals (and `STRIPE_KEY`), yet none appears
  in the response, snippet, stored detail or any DB table (redaction markers
  present); recorded summary states no repository code was executed.
- **Investigations** (3: `PAY-001`, `B105`, `WEBSITE-MISSING-CSP`): all
  `completed` via the deterministic provider, `ai_generated=false`, no model
  claimed, confidence clamped, evidence sufficiency checked, structured
  assessment fields populated with validation steps bounded; each has 4 agent
  runs; finding moved to `triaged`; `investigation_completed` event written.
- **Remediation flow**: fix proposal without `file_content` refused; two
  synthetic F401 findings each produced a deterministic minimal patch
  (1 file, 0 additions, 1 deletion, diff parses, CI config untouched, no
  secret literals, size ok, namespaced fix branch, no base commit claimed,
  awaits human approval) and a validation record that is **partial /
  `static_only`** with 6 checks (diff_parses, ci_configuration_untouched,
  no_secret_literals, diff_size, repository_tests, sandbox_validation), tests
  `not_run` — never claimed as passed. Proposing moved findings to
  `in_progress`; PR before approval refused; author self-approval refused;
  approval without acknowledging tests-not-run refused; a second reviewer
  (admin) approved with acknowledgement; terminal patch cannot be re-decided;
  approval never marks the finding fixed (no finding is claimed fixed).
- **PR request**: recorded as **blocked** (`github_not_configured`), no PR
  number or URL invented, body has summary/validation/no-auto-merge/no-deploy
  claim; retry updates the same record in place (exactly 1 row).
- **Summary + DB consistency**: 3 repos (`python` 1, `typescript` 1,
  `unknown` 1; 2 demo); scans 6 in 24h, 0 queued, 0 failed;
  `findings_open=39` (= open 34 + triaged 3 + in_progress 2), critical 1,
  high 8, medium 19, low 11; scanners website_health 15, payment-reliability
  11, ruff 6, eslint 3, bandit 2, npm-audit 2; patches 2 approved, pending 0;
  pull_requests_open 0; installations 0. DB counts: 39 findings, 54
  occurrences, 12 finding events, 3 investigations, 12 agent runs, 2 patches /
  2 files / 2 validations / 2 approvals, 1 PR row, 47 repository audit events.
  Audit trail covers repository.registered, scan.queued, scan.blocked,
  scan.started, scan.succeeded, payment.checks_completed,
  investigation.started/completed, patch.submitted/approved,
  pull_request.requested/blocked. **No raw secret literal exists in any table
  and the repository canary file was not created** (no repo code executed);
  the controlled site saw only the expected bounded paths.

Honest observations from the run (not failures, but worth knowing):

1. **Root-document website findings store `file_path=""`** (normalizer strips
   a leading `/`); the affected URL is kept in `evidence.url`. The other 5
   website rules carry the affected path.
2. **`findings_open` / `open_only` mean "unresolved"** (open + triaged +
   in_progress = 39); `status=open` alone is 34.
3. **Repository `full_name` is lowercased but not slugified** — stored as
   `audit-lab/controlled-backend`.
4. **Worker stdout is JSON log lines followed by one plain status line**;
   scripts must compare the last non-empty line.

### 0.2 Guided UI-driven workflow verification — 2026-12-17 UTC

**Local services started with the README method (nothing reset):**

- Backend: `uvicorn app.main:app --host 127.0.0.1 --port 8000` from `backend/`
  with `DATABASE_URL` pointed at a working copy of the historical GuardKnight
  evidence database (`.audit/ui_run/agentops_ui.db`, copied from
  `.audit/real_audit/real_audit.db`). The historical DB was left untouched; no
  database was reset, no admin was created and no credential/secret was printed.
- Worker: `python -m app.worker.scan_worker --interval 2` against the same DB.
- Frontend: `npm run dev` at `http://localhost:5173` (Vite proxies `/api`).

**Running-API checks (read-only, admin dev demo account):** login 200;
`GET /code/repositories` returned `guardknight/guardknight-web` with
`website_url=https://guardknight-web.vercel.app/`; `GET /code/audit-modules`
returned all 8 modules with honest statuses (`partial` for modules with
supported static/website checks, `requires_configuration` where sandbox
execution is required); `GET /code/findings?repository_id=...` returned the
single historical finding `96927c2c-04ba-4b11-ab2c-14719b4f9a75`
(`WEBSITE-WEAK-CSP`, severity `low`, status `open`, `affected_layers
["deployment","frontend"]`, `primary_layer deployment`, `file_path ""`,
`start_line null`, evidence `{url, weak_directives: ["'unsafe-inline'"]}`, 4
false-positive considerations); `layer=deployment` and `layer=frontend` filters
include it while `layer=backend` and `layer=payment` exclude it;
`POST /code/findings/{id}/developer-prompt` returned `analysis_mode
deterministic`, `ai_generated false`, `location_verified false`, location = the
site URL, 4 test cases, 7 validation steps, 5 limitations, and the prompt
mentions `vercel.json`, "Do not assume backend framework settings control a
separately hosted frontend", "not a verified source location" and never
auto-modifies the repo; `GET /code/reports/audit?repository_id=...` returned 1
finding, counts low 1 / frontend 1 / deployment 1 / status open 1, all 8
modules, 14 explicitly listed unsupported/blocked checks,
`sandbox_available false`, 0 patches, and 145 lines of Markdown with the
required headings. The finding remained `open`/`low` after the prompt and
report.

**Browser verification on `http://localhost:5173` (signed in via the local
dev-only demo account panel; credentials never printed):**

1. Dashboard renders live data and the sidebar exposes Guided audit, Connections
   and Audit report.
2. `/code/audit?repository=025f4e6e-...`: guided workflow pre-selects
   `guardknight/guardknight-web`, shows website authorization ready, GitHub not
   linked, 5 of 8 modules selected / runnable, honest per-check statuses, and
   the optional AI Calling module (VOICE-001..008 supported; live provider
   tests unsupported). No scan was queued.
3. `/code/connections`: website form has organization, name, URL, explicit
   authorization checkbox, connection test, target repo and limitations; GitHub
   card says not configured with missing settings and has no password/PAT
   fields; connected repositories table lists GuardKnight.
4. `/code/findings?repository=...`: severity/layer/status/category filters; the
   finding shows Low, `WEBSITE-WEAK-CSP`, scanner `website_health`, Deployment
   and Frontend layers, Open.
5. `/code/findings/96927c2c-...`: no invented file/line ("The scanner did not
   capture a snippet."), evidence, business impact, false-positive
   considerations, detection source, deterministic-only AI notice; "Generate
   developer prompt" returned "DETERMINISTIC ANALYSIS · deterministic",
   "location not verified — none invented", "No verified source location is
   available for this finding.", "Copy Developer Prompt" button, the Vercel
   hosting-layer warning and no `file:line`.
6. `/code/reports/audit?repository=...`: Final audit report rendered executive
   summary (1 low finding; Frontend 1, Deployment 1; 1 scan succeeded; no
   sandbox), 14 unsupported checks, Validation & approval with sandbox disabled
   and Patches/Blocked/Passed/Pending all 0, the finding with evidenced URL
   location and "validation: not started", Copy Markdown / Download report.md,
   and raw Markdown (146 lines) without invented locations.
7. Browser console: no errors/exceptions (only React Router v7 future-flag
   warnings); all API requests returned 200.

Screenshots (gitignored `.audit/shots/verify_*.png`): dashboard, guided audit
(overview/scope/AI Calling), connections, findings, finding detail (top,
context, investigations, fix assistant before/after prompt), audit report
(top/full/raw Markdown).

**Preserved evidence / not done on purpose:** the historical finding was not
closed, downgraded or duplicated; no repository scan was re-run during UI
verification; `.audit/real_audit/real_audit.db` and its verification reports
were not modified.

---

## 1. Feature classification (current, evidence-based)

`implemented` = code exists. `tested` = covered by the passing suite (mostly with
mocked network). `blocked` = needs external config/infra. `unsupported` = no
implementation exists.

| # | Real-world step | Status | Evidence / limitation |
| --- | --- | --- | --- |
| 1 | Website registration | implemented + tested (live-local) | `POST /code/repositories` stores authorized `website_url`; `website_audit.normalize_website_url` validates syntax. Live E2E: missing authorization, authorization without URL and duplicate registration rejected |
| 2 | Website health scan | implemented + live-verified locally; **blocked in production** | Worker `website_health` executor (`WebsiteAuditExecutor`); SSRF-protected bounded same-host probes. Live E2E against controlled loopback site: 15 evidence-backed findings, rescan updates in place. Production has no worker, so jobs stay `queued` until one is run (§3) |
| 3 | Repository scan | demo_fixture live-verified locally; sandbox + live **blocked** | `demo_fixture` replays labelled fixtures (live E2E: 6 backend + 5 frontend findings, zero duration); `sandbox` fails closed unless `SANDBOX_EXECUTION_ENABLED` + remote runner (live E2E: job blocked immediately, no findings, no canary file) |
| 4 | FE/BE issue classification (`affected_layers`) | implemented + tested + UI-verified | `audit_taxonomy.classify_layers` + per-rule/path heuristics classify findings into `frontend`, `backend`, `api`, `database`, `payment`, `ai_calling`, `deployment`, `dependencies` with `primary_layer`, `business_impact`, `false_positive_considerations`, `detection_source` computed from stored evidence; findings API supports `layer`/`category` filters. Verified: `WEBSITE-WEAK-CSP` → `["deployment","frontend"]` (primary deployment); bandit B608 in `backend/api/routes/orders.py` → backend primary + api + database; eslint in `frontend/src/components/Banner.tsx` → frontend; PAY-002 → payment; hard-coded secret in `backend/config.py` → backend + dependencies; UI layer filters + tags for GuardKnight (§0.2). Limitation: classification is deterministic rule/path heuristics, not AST-level semantic analysis; multiple layers only added by explicit rules |
| 5 | Security finding evidence | implemented + live-verified locally | Header/TLS/cookie/latency/link/API/asset/debug findings carry observed evidence (status/header/URL/latency). Live E2E: 15 findings with evidence; root-document rules keep `file_path=""` and the URL in `evidence.url` |
| 6 | Payment checks | implemented + live-verified locally | `POST /code/repositories/{id}/payment-checks` (`OperatorUser`); deterministic static rules over supplied files; secret redaction; no code execution, no provider contact. Live E2E: 4 files → 11 findings (1 critical `PAY-001`), redaction verified in response, snippet, stored detail and DB |
| 7 | AI root-cause analysis | implemented; deterministic path live-verified + UI-verified; **live LLM blocked** | LangGraph agents; structured investigation response exposes `analysis_mode`, `ai_generated`, issue/why/where/evidence/root-cause/security impact/business impact/confidence/developer action so the workspace shows the 9 questions; live E2E under `LLM_PROVIDER=mock`: 3 investigations `completed`, `ai_generated=false`, no model claimed, finding → `triaged`; UI shows "Deterministic investigations only — LLM_PROVIDER=mock". Live Gemini needs `LLM_API_KEY` (live quality unproven) |
| 8 | Remediation proposal | implemented + live-verified locally | `POST /code/findings/{id}/fix-proposals`; live E2E: deterministic F401 minimal diff (1 deletion), missing `file_content` refused |
| 9 | Validation status | implemented + live-verified locally | `POST /code/patches/{id}/validate`; live E2E: status `partial`, mode `static_only`, 6 checks, tests `not_run` and sandbox step blocked — never claimed passed |
| 10 | Human approval / rejection | implemented + live-verified locally | `POST /code/patches/{id}/decision`; live E2E: PR before approval refused, author self-approval refused, tests-not-run acknowledgement required, terminal patch cannot be re-decided, approval never marks finding fixed |
| 11 | GitHub PR eligibility | implemented, **blocked by config** (confirmed live-local) | `POST /code/patches/{id}/pull-request` gated on `github_configured`; live E2E: request recorded as `blocked` (`github_not_configured`) with no invented PR number/URL; retry updates the same record |
| 12 | Audit scope modules (scope + support honesty) | implemented + tested + UI-verified | `GET /api/v1/code/audit-modules` returns 8 modules (`frontend_security`, `backend_security`, `api_security`, `database_security`, `payment_security`, `deployment_configuration`, `dependency_secret_analysis`, `ai_calling_security`) with per-check mode/status/note; sandbox checks are `requires_configuration` while `sandbox_execution=false`; manual/live-provider checks are `unsupported`; `ScanRequest.modules` validated (unknown modules → 422; modules that run no repository scanners → 422; sandbox-only selection → job `blocked` with `sandbox_not_configured`; website-only modules on a website repo → `queued`). UI guided audit selector verified with honest statuses (§0.2) |
| 13 | Website connection test | implemented + tested + UI-verified | `POST /api/v1/code/website-test` (`AdminUser`) validates URL, authorization confirmation and SSRF safety without any outbound request (`reachability: not_probed`); private/loopback/link-local/non-HTTP targets return `valid=false`; `eligible_for_website_audit` requires `authorized=true`. UI Connections page shows organization, name, URL, authorization checkbox, connection test, limitations |
| 14 | Developer fix assistant | implemented + tested + UI-verified | `POST /api/v1/code/findings/{id}/developer-prompt` (any authenticated user, org-scoped) returns recommended solution, `location_verified` flag, implementation explanation, copyable developer prompt, test cases, validation instructions, regression risk and limitations; deterministic unless a stored investigation used live AI (`developer_assistant.py`). GuardKnight prompt verified deterministic, location = site URL with `location_verified=false`, Vercel-layer warning, no auto repo modification; UI "Copy Developer Prompt" button (§0.2) |
| 15 | Final audit report | implemented + tested + UI-verified | `GET /api/v1/code/reports/audit?repository_id=` (org-scoped, 404 for another org's repo) returns structured JSON + Markdown with executive summary, scope/targets, counts by severity/layer/status, findings detail (layers, evidenced location, root cause, developer instructions, suggested fix, validation status), 8-module check support, explicit `unsupported_checks`, validation (sandbox note, static-only note, patch counts), recommendations and residual risks. UI page `/code/reports/audit` verified with GuardKnight (§0.2) |
| — | AI calling / voice integration | **static analysis implemented + tested + UI-verified; live provider integration unsupported** | `scanners/voice_checks.py` (VOICE-001..008 deterministic over supplied authorized files, secret scrubbing, no execution/provider contact), `voice_check_service.py`, `POST /code/repositories/{id}/voice-checks` (`OperatorUser`), `voice_checks` capability + scope note, `ai_calling_security` audit module, repository detail "AI Calling checks" tab. Live call/provider integration tests stay `unsupported` in the module catalogue and report. Details in §6 |

---

## 2. Pending migrations & production database safety

### 2.1 Exact migration order (linear, single head)

1. `8b16878b9c53` — initial_schema (base)
2. `76e7281e8895` — add_user_token_version
3. `8bdb180c0db9` — code_intelligence_foundation
4. `a3f8c1d92e47` — intelligence_hardening
5. `c4d9e7a21f05` — add_created_at_indexes
6. `d7f2a9c4b1e6` — add_llm_usage_status
7. `f3a1c8d5e2b7` — add_website_scanning_and_investigation_fields → **HEAD**

`alembic upgrade head` verified on a throwaway SQLite DB (current = `f3a1c8d5e2b7`,
`alembic check` reported no pending operations). Temporary DB deleted.

### 2.2 Production revision is UNVERIFIED

- Local dev SQLite is at `a3f8c1d92e47` (three behind): **3 pending** locally —
  `c4d9e7a21f05`, `d7f2a9c4b1e6`, `f3a1c8d5e2b7`.
- The production PostgreSQL revision **cannot be read from this repo or the
  public health endpoints.** It must be read with `alembic current` against the
  production `DATABASE_URL` while the existing service is still running/booting.
- Render free Postgres: **no automated backups**, and the free instance **expires
  after 30 days**. The backend Docker entrypoint runs `alembic upgrade head`
  automatically on every deploy.

### 2.3 PostgreSQL compatibility

All pending migrations are **additive** (new nullable/defaulted columns, new
tables, indexes). `f3a1c8d5e2b7` uses `sa.JSON`/server defaults — safe on
PostgreSQL. No destructive column drops/renames in the pending set. Downgrades
exist but a restore from a verified export is the reliable rollback (see §7).

### 2.4 Required backup + verification (do NOT skip)

Because the entrypoint auto-migrates on deploy, the backup **must exist before the
next deploy of new code**, not merely before a manual `alembic upgrade`.

Manual steps (read-only until backups are verified; **never print credentials**):

1. Render Dashboard → the Postgres instance → **Connect** → copy the
   **External Database URL** into a local `PGURL` variable. Do not echo it.
   ```
   $env:PGURL = Read-Host -AsSecureString 'Paste External Database URL'  # paste, never echo
   ```
2. Take a custom-format logical export from a trusted machine with `pg_dump`
   (schema + data). Write the URL to a temporary `.pgpass`-style mechanism or
   pass via `PGSERVICEFILE`; never paste it into shell history/logs.
   ```
   pg_dump --format=custom --no-owner --no-privileges `
           --file=agentops_prod_2026-12-16.dump "$env:PGURL"
   ```
3. **Verify the dump is restorable without applying it:**
   ```
   pg_restore --list agentops_prod_2026-12-16.dump > dump_manifest.txt
   ```
   Confirm it lists the expected tables (see §2.5). Store the dump + manifest off
   Render (Render free has no backups).
4. Record the pre-migration revision (read-only):
   ```
   $env:DATABASE_URL = "$env:PGURL"
   .venv\Scripts\alembic.exe current      # record the exact revision hash
   ```
5. Only after 2–4 succeed may the deploy that triggers `alembic upgrade head`
   run.

### 2.5 Tables the dump must contain (verified against migrations)

44 application tables **plus** `alembic_version` at head `f3a1c8d5e2b7`
(counted from `op.create_table` across all 7 migration files):

- **Initial schema `8b16878b9c53` (23):** `organizations`, `roles`, `services`,
  `users`, `audit_events`, `incidents`, `knowledge_documents`, `log_sources`,
  `service_dependencies`, `user_roles`, `agent_runs`, `alerts`,
  `incident_events`, `knowledge_chunks`, `log_events`, `agent_steps`,
  `incident_reports`, `remediation_plans`, `evidence_items`,
  `llm_usage_records`, `remediation_actions`, `approvals`, `action_executions`.
- **Code-intelligence foundation `8bdb180c0db9` (18):** `github_installations`,
  `webhook_events`, `repositories`, `findings`, `repository_access`,
  `repository_audit_events`, `scan_jobs`, `code_investigations`,
  `finding_comments`, `finding_events`, `finding_occurrences`,
  `patch_proposals`, `scan_executions`, `code_agent_runs`, `patch_approvals`,
  `patch_files`, `patch_validations`, `pull_requests`.
- **Intelligence hardening `a3f8c1d92e47` (3):** `github_install_states`,
  `organization_invites`, `code_artifacts`.

Plus `alembic_version` (single head). The later revisions are column/index
changes only, all additive:

- `76e7281e8895` — adds `users.token_version`;
- `c4d9e7a21f05` — adds `created_at` indexes on `github_install_states`,
  `organization_invites`, `code_artifacts`;
- `d7f2a9c4b1e6` — adds `llm_usage_records.usage_status`;
- `f3a1c8d5e2b7` — adds `repositories.website_url` / `website_authorized` /
  `last_website_scan_at` and six `code_investigations` assessment columns
  (`affected_component`, `business_impact`, `recommended_remediation`,
  `validation_steps`, `auto_remediation_safe`,
  `requires_manual_investigation`).

A dump taken **before** the deploying migration therefore will not yet contain
the newest columns; that is expected. Verify the table list in the manifest,
and let `alembic upgrade head` (or the restored revision check in §2.4 step 4)
account for the columns. An earlier draft of this checklist listed `logs`,
`reports`, `patches`, `llm_usage` — those names do not exist; the real tables
are `log_events`, `incident_reports`, `patch_proposals`, `llm_usage_records`.

### 2.6 If dashboard access is required

- If you cannot run `pg_dump` externally: Render Dashboard → Postgres → **Backups**
  tab. On the **free** plan there are no backups, so a paid instance or an
  external `pg_dump` is mandatory before migrating. Do not upgrade/migrate on the
  assumption that a backup exists.
- Do not run `alembic upgrade`/`downgrade` from a machine you cannot fully audit;
  the entrypoint will apply `head` on deploy regardless.

---

## 3. Worker deployment plan (Render free tier)

### 3.1 What exists (verified)

- DB-backed queue `scan_jobs`, `ScanJobRepository.claim_next` uses
  `SELECT … FOR UPDATE SKIP LOCKED` on PostgreSQL (SQLite uses a guarded
  `UPDATE … WHERE status='queued'` + rowcount).
- Leases: `CODE_SCAN_LEASE_SECONDS=900`; `CODE_SCAN_MAX_ATTEMPTS=2`;
  `recover_expired()` requeues or fails expired `RUNNING` jobs.
- Dedupe: 300s bucket + unique `(organization_id, dedupe_key)`; active job reuse;
  terminal jobs clear `dedupe_key`.
- Worker `run_once`: `recover_expired` → `claim_next` → audit `scan.started` →
  `executor_for(mode)`. Success ⇒ `SUCCEEDED`; `SandboxUnavailable` ⇒ `blocked`;
  other exception ⇒ `FAILED`.
- Executors: `demo_fixture`, `website_health`, and `sandbox` dispatch. **The
  worker never executes repository code locally** — sandbox work is sent to a
  remote runner and fails closed otherwise.

### 3.2 Current production reality

- `render.yaml` deploys **one free web service + free Postgres**; **no worker**.
- `docs/RENDER_DEPLOYMENT.md` confirms: without a worker, repository scans stay
  `queued`. **A queued scan is never reported as completed.**
- Render free has **no free worker plan, no shell, ephemeral disk**, and services
  sleep when idle.

### 3.3 Safe options (in order of preference)

1. **Manual one-shot drain (lowest risk, no new code):** run
   `python -m app.worker.scan_worker --once` against production from an operator
   machine with the production `DATABASE_URL`, one job at a time, only when a
   real scan is requested. Concurrency is safe (SKIP LOCKED + leases), but each
   invocation claims at most one job. This does **not** run untrusted code.
2. **External scheduler:** a cron/Actions job calling the same `--once` command
   on an interval. Same safety properties; adds an external secret store for
   `DATABASE_URL`.
3. **Persistent worker on a paid host** (not Render free): a small always-on
   container running `scan_worker --interval` — the only option that drains the
   queue continuously and reliably.

### 3.4 What NOT to do

- Do not add a `type: worker` block to `render.yaml` expecting free-tier support.
- Do not build a worker that executes repository code directly; keep the
  `sandbox` → remote-runner boundary and the `SANDBOX_EXECUTION_ENABLED=false`
  fail-closed default.
- Do not surface `queued` as `completed` anywhere in UI/API/reporting.

---

## 4. Required environment variables (names only)

### 4.1 Render (backend) — set in dashboard/Blueprint

- Core: `APP_ENV`, `DEBUG`, `SECRET_KEY`, `DATABASE_URL`
- CORS/origin: `FRONTEND_ORIGIN`, `CORS_ORIGINS`
- LLM: `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` (optional: `LLM_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES`, `LLM_MAX_OUTPUT_TOKENS`)
- Access: `ALLOW_PUBLIC_REGISTRATION`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` (remove after first boot)
- Rate limiting: `RATE_LIMIT_BACKEND` (optional `REDIS_URL`)
- Worker/scan: `CODE_SCAN_LEASE_SECONDS`, `CODE_SCAN_MAX_ATTEMPTS`, `CODE_WORKER_POLL_SECONDS`, `CODE_DEMO_SCANS_ENABLED`, `CODE_ARTIFACT_DIR`
- Sandbox (keep disabled unless a real runner exists): `SANDBOX_EXECUTION_ENABLED`, `SANDBOX_RUNNER_URL`, `SANDBOX_RUNNER_TOKEN`
- Website audit (optional tuning): `WEBSITE_SCAN_TIMEOUT_SECONDS`, `WEBSITE_SCAN_ALLOWED_HOSTS`
- GitHub App (only when enabling PRs): `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_APP_SLUG`, `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`

### 4.2 Vercel (frontend)

- `VITE_API_BASE_URL` (build-time; must match the Render API `/api/v1` URL)
- CSP `connect-src` in `frontend/vercel.json` must name the Render API host.

> `CORS_ORIGINS` must be a JSON array in env (pydantic-settings JSON-decodes list
> fields). Use the exact Vercel production origin; no wildcard, no trailing slash.

---

## 5. GitHub App configuration checklist (by name)

1. Create the GitHub App; record `GITHUB_APP_ID` and `GITHUB_APP_SLUG`.
2. Generate + download an RSA private key → store as `GITHUB_APP_PRIVATE_KEY`
   (multi-line; escaped `\n`/literal newlines are normalized).
3. Set a webhook secret → `GITHUB_WEBHOOK_SECRET`; point the webhook at
   `https://agentops-intelligence-api.onrender.com/api/v1/code/github/webhook`.
4. Set callback/OAuth values → `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`.
5. Subscribe to events: installation, installation_repositories, push,
   pull_request.
6. Verify `/code/capabilities` reports GitHub as connected only after a real
   installation callback (never assume from env alone).
7. Confirm AgentOps **never pushes branches** — it opens PRs only after a manually
   pushed branch exists; PR creation is gated on `github_configured`.

---

## 6. AI calling / voice coverage (static analysis implemented)

### 6.1 What exists now (verified 2026-12-17)

The earlier gap ("no telephony or voice integration exists") is closed for
**static analysis only**:

- **Analyzer** — `backend/app/scanners/voice_checks.py`: deterministic
  `analyze_voice_files()` over supplied authorized files, rules `VOICE-001..008`
  (webhook signature verification, hard-coded provider secret, idempotency,
  transcript/PII logging, timeout/retry, unsafe AI tool actions, direct terminal
  call-state mutation, non-constant-time signature comparison). Secret literals
  are scrubbed before persistence. No code is imported/executed and no provider
  is contacted.
- **Service + API** — `voice_check_service.py` and
  `POST /api/v1/code/repositories/{id}/voice-checks` (`OperatorUser`), creating a
  succeeded `voice_static` scan job labelled `audit_modules:
  ["ai_calling_security"]` with explicit notice + 5 limitations, redacted
  findings via the existing ingest path, repository event
  `voice.checks_completed` and audit action `code.voice_checks_run`.
- **Capabilities + catalogue** — `/code/capabilities` reports
  `voice_checks: true` with a scope note; the audit module catalogue includes the
  optional `ai_calling_security` module (VOICE-001..008 checks `supported`; live
  provider integration tests `unsupported` with a note).
- **UI** — repository detail page "AI Calling checks" tab (engineer-gated run,
  per-file path/content inputs, notice + limitations shown verbatim, findings
  linked with `layer=ai_calling`); guided scope selector lists the module as
  optional static analysis.
- **Tests** — `tests/test_audit_workflow.py`
  (`test_voice_analyzer_is_scoped_and_scrubs_secrets`,
  `test_voice_checks_persist_ai_calling_findings_and_are_org_scoped`) and the
  UI browser verification (§0.2).

### 6.2 Explicitly not implemented (by design)

- Live call initiation, provider connections (Twilio/Vonage/Plivo/Retell/Vapi
  or any other), live webhook receiving, live provider integration tests,
  transcript/PII ingestion and any stub/mock provider client. These stay
  `unsupported` in the module catalogue, the report's unsupported-checks list
  and the UI; no fake provider integration exists.
- Production enablement requires the normal deploy approval path (§11);
  nothing was deployed or migrated to ship this.

---

## 7. Rollback plan

1. **App rollback:** Render Dashboard → service → **Rollback** to the previous
   successful deploy. Vercel → promote previous production deployment.
2. **DB rollback (preferred):** restore the verified export from §2.4:
   ```
   pg_restore --dbname "$env:PGURL" --clean --if-exists --no-owner agentops_prod_2026-12-16.dump
   ```
3. **Alembic downgrade (secondary, only if the dump is unavailable):**
   ```
   .venv\Scripts\alembic.exe downgrade <target_revision>
   ```
   Confirm the target revision recorded in §2.4 step 4 before downgrading.
4. Re-verify with the §9 smoke tests after rollback.

---

## 8. Security risks to track

- **Free Postgres expires in 30 days and has no backups** — the top data-loss risk.
- **No production worker** — scans silently stay `queued`; do not present them as
  done.
- **Sandbox disabled** — no live repo-code scanning today; enabling it requires a
  real isolated runner + token.
- **Live Gemini** needs `LLM_API_KEY`; offline tests are mocked, so live quality is
  unproven until a real keyed run.
- **CORS/CSP pinned** — a stale origin/host silently fails closed (by design);
  keep Render `CORS_ORIGINS` and Vercel CSP in sync.
- **GitHub App secrets** are high-value; keep out of Git and logs; rotate on
  exposure.
- **`BOOTSTRAP_ADMIN_*`** must be removed after first successful boot.
- Website audit only probes the authorized target; cross-host redirects are not
  followed; browser console capture is explicitly unsupported.

---

## 9. Production smoke-test commands (read-only)

Run after any deploy; all are non-mutating:

```powershell
# Backend liveness / readiness
Invoke-RestMethod https://agentops-intelligence-api.onrender.com/health
Invoke-RestMethod https://agentops-intelligence-api.onrender.com/api/v1/health
Invoke-RestMethod https://agentops-intelligence-api.onrender.com/api/v1/health/ready

# Capabilities (requires a bearer token; expect 401 without one)
# Invoke-RestMethod -Headers @{ Authorization = "Bearer <token>" } `
#   https://agentops-intelligence-api.onrender.com/api/v1/code/capabilities

# Frontend
Invoke-WebRequest -UseBasicParsing https://agentops-intelligence.vercel.app/ | Select-Object StatusCode

# DB revision (operator machine, after backup verified; read-only)
.venv\Scripts\alembic.exe current   # with DATABASE_URL pointed at the verified prod URL
```

Expected: root `/health` and `/api/v1/health` 200 after cold start;
`/api/v1/health/ready` 200 with DB ok; capabilities 401 unauthenticated.

---

## 10. Genuinely usable today (no new infra)

Locally proven end-to-end this session (real API process, real worker `--once`,
real SQLite and real HTTP probe of a controlled loopback site — 652/652
assertions, see §0.1):

- Incident intake → investigation → root-cause → remediation plan → approval →
  verification → reporting (synchronous, in the API).
- Website registration + SSRF-safe health scan via the one-shot worker
  (`python -m app.worker.scan_worker --once`): 15 evidence-backed
  header/HTTPS/latency/link/API/asset/banner/debug findings; rescan updates in
  place; browser console capture explicitly unsupported.
- Demo-fixture repository scans (labelled, zero execution) for backend and
  frontend repositories.
- Static **Payment Reliability** checks on supplied source (11 findings in the
  harness; secret redaction verified in response, snippet, stored detail and
  DB; no code executed).
- Deterministic **investigations** (`ai_generated=false`), deterministic
  **fix proposals** (F401 minimal diff), patch **validation**
  (`partial`/`static_only`, tests never claimed as run), **human approve/
  reject**, and PR request honestly **blocked** with no invented identifiers.
- Audit trail, RBAC, multi-org isolation, rate limiting, dashboard summary and
  trend consistency with the database.
- **Guided UI-driven AI security analyst workflow** (`/code/connections` →
  `/code/audit` → `/code/findings` → finding detail investigation/fix assistant
  → `/code/reports/audit`): website connection test, audit-module selection
  with honest support statuses, findings with affected-layer tags/filters,
  deterministic AI investigation workspace (9 structured answers, labelled
  "Deterministic" unless live AI is configured), developer fix assistant with
  copyable prompt + test cases + validation steps + regression risk, and a
  downloadable/scoped final audit report that lists unsupported checks and
  static-only validation. UI-verified against the preserved GuardKnight
  evidence (§0.2).
- Static **AI Calling / voice** checks (VOICE-001..008 over supplied source
  text; no code executed, no provider contacted, limitations shown verbatim).
- AI root-cause via the LLM workflow (**requires `LLM_API_KEY`**; offline-tested,
  not live-verified — live quality unproven).

**Not usable until configured/approved:** production website or repository
scans (no worker on Render — jobs stay `queued`), live repository sandbox
scanning (`SANDBOX_EXECUTION_ENABLED=false`, no remote runner), GitHub App
synchronisation and PR creation (no GitHub App credentials), live Gemini/LLM
investigations (`LLM_PROVIDER=mock`, no `LLM_API_KEY`), and live AI-calling
provider integration/call tests (static analysis only; listed unsupported).

---

## 11. Proposed actions requiring explicit approval (STOP gate)

Nothing below has been executed. Each needs your go-ahead, and each carries risk.

1. **Back up production Postgres** (§2.4) and verify the dump manifest. *Risk:*
   read of prod data; requires the External DB URL handled securely.
2. **Deploy backend that triggers `alembic upgrade head`.** *Risk:* applies 1–3
   pending migrations; only after §2.4 backup is verified.
3. **Run a worker one-shot** (`scan_worker --once`) against prod to drain scans.
   *Risk:* claims a job; only run when a real scan is requested.
4. **Set `LLM_API_KEY` / GitHub App env vars** and redeploy. *Risk:* enables live
   AI/PR paths; must keep secrets out of Git/logs.
5. **Commit / push / deploy** the 94 working-tree entries (2 staged, 55
   modified, 37 untracked — includes the guided workflow UI, audit taxonomy,
   audit modules, voice static checks, developer prompt, audit report and
   tests). *Risk:* publishes uncommitted work and requires the backup/migration
   gate in §2; explicitly deferred.

Awaiting your instruction before any of the above.
