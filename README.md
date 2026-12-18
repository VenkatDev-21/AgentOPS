# AgentOPS

> **Evidence First. AI Second. Human Approval Before Changes.**

AgentOPS is an AI-assisted application and deployment troubleshooting platform. It connects
your repositories and web endpoints, runs deterministic static analysis and bounded website
audits, investigates findings with a labelled AI provider (or a deterministic offline
fallback), and proposes fixes that **require named human approval** before anything is
validated further or turned into a pull request. Nothing is executed on the API host, nothing
is auto-merged, and nothing is auto-deployed.

- **Backend** — FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, Pytest, Ruff
- **Frontend** — React 18 + TypeScript + Vite, Tailwind, Recharts, TanStack Query
- **Defaults to offline** — deterministic `mock` LLM, no API key, no network egress
- **Roles** — Admin and Developer (stored as `engineer` in the database and API)

---

## Quick start (two terminals)

### 1. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env          # edit SECRET_KEY if you like
alembic upgrade head                 # create the schema
python -m app.seed                   # demo organization, roles and two accounts
uvicorn app.main:app --reload        # http://127.0.0.1:8000/docs

# second terminal, same venv: the scan worker
.\.venv\Scripts\python.exe -m app.worker.scan_worker --interval 2
```

### 2. Frontend

```powershell
cd frontend
npm install
npm run dev                          # http://localhost:5173
```

Vite proxies `/api` to `http://localhost:8000`, so the browser stays same-origin and
`VITE_API_BASE_URL` can stay at its default `/api/v1`.

### 3. Demo accounts (development only — refused when `APP_ENV=production`)

| Role | Email | Password | Can do |
| ---- | ----- | -------- | ------ |
| Admin | `admin@agentops.dev` | `Admin@12345` | everything, including people & roles, audit trail, repository registration, GitHub App and code settings |
| Developer | `engineer@agentops.dev` | `Engineer@12345` | trigger scans, investigate findings, propose/validate/decide fixes, open pull requests, read all project data |

These exist only in a database seeded by `python -m app.seed`. The seed refuses to run
when `APP_ENV=production`, so a production database has no default credentials at all.
The `/login` screen lists them only in a development build: `npm run dev` shows the
panel, while `npm run build` (and therefore the Docker image) compiles the account list
and its passwords out of the bundle. A deliberate demo image can opt back in with
`docker compose build --build-arg VITE_DEMO_ACCOUNTS=true frontend` — do not do that for
an image other people can reach.

### 4. Docker (PostgreSQL + API + worker + nginx)

```powershell
Copy-Item .env.example .env          # next to docker-compose.yml
docker compose up --build            # http://localhost:8080
```

`docker compose` runs PostgreSQL 16, the API (migrations applied by
`backend/docker-entrypoint.sh`), the scan worker and an nginx image serving the built SPA
with `/api` proxied to the backend.

---

## What the product does

| Area | Capability |
| ---- | ---------- |
| **Dashboard** | Portfolio summary from real database aggregates: repository count, findings by severity/status, 14-day trend, pending approvals. |
| **Projects** | Register repositories (manual or synced from a GitHub App installation), edit language/scanners/website URL, disconnect, and open a repository's scans and findings. |
| **Analysis** | Guided audit workflow (`/code/audit`) over the selected repository, scan launcher and history, scan detail with executions/blocked reasons/artifacts, website audit (`website_health` mode, explicit authorization + SSRF guard), audit modules catalog, and the final audit report. |
| **Findings & Fixes** | Filterable findings explorer, finding detail with occurrences/timeline/comments/investigations, fix proposals with unified diffs, static validation, approvals, pull-request records, and the approval queue. |
| **Integrations** | GitHub App status and connection, provider connections (GitHub / Vercel / Render / Neon), and admin-only GitHub installation management. |
| **Settings** | Profile, password change, admin-only people & roles, invitations, audit trail with LLM usage ledger, and admin-only code settings. |

### Pipeline

1. **Register** a repository (Admin) — manual entry or GitHub App installation sync.
2. **Scan** (Developer) — queued in SQLite/PostgreSQL and executed by the worker. Demo
   repositories replay labelled fixtures (`is_demo=true`); real repositories require a
   provisioned sandbox runner and are recorded `blocked` with an explicit reason until then.
   Sandbox scans never execute repository code on the API host or worker.
3. **Findings** — normalized, fingerprinted, deduplicated, secret-redacted, and tracked with
   occurrences and timeline events.
4. **Investigate** — Gemini when configured (`LLM_PROVIDER=gemini`), otherwise the
   deterministic offline provider. Every result is labelled with provider, model and
   `ai_generated`.
5. **Fix proposal** — unified diffs with static validation evidence. High-risk domains
   (authentication, payments, database, infrastructure, security) and `WEBSITE-*` findings
   are never auto-remediated and require manual review.
6. **Human approval** — the author cannot approve their own patch; a second Developer or an
   Admin must decide, and approving a partially validated patch requires an explicit
   "tests were not executed" acknowledgement.
7. **Pull request** — only for approved patches when a GitHub App installation and a pushed
   fix branch exist; otherwise a `blocked` record with a reason is stored. AgentOPS never
   merges or deploys.

---

## Status

Verified on 2026-12-18 against the cleaned repository (see
[docs/FINAL_SUBMISSION_REPORT.md](docs/FINAL_SUBMISSION_REPORT.md) for the full report):

- Backend tests: **303 passed, 1 skipped**; `ruff check app tests` clean.
- Frontend: `npx tsc --noEmit` clean, **42 tests passed** across 7 Vitest files,
  `npm run build` succeeded.
- Live smoke check (local backend + Vite dev proxy): **50/50 checks passed** — health probes,
  six navigation routes, Admin and Developer login, read workflows and RBAC (403/401).
- `alembic upgrade head` applies cleanly to a fresh database, including the migration that
  removes the retired `viewer` role from existing rows. An existing development database
  (`backend/agentops.db`) may need `.\.venv\Scripts\python.exe -m alembic upgrade head`
  before first use; this is additive and preserves existing rows.
- Setup guides: [GitHub App](docs/GITHUB_APP_SETUP.md) ·
  [Scanners](docs/SCANNER_CONFIGURATION.md) · [Worker](docs/WORKER_SETUP.md) ·
  [Sandbox](docs/SANDBOX_SECURITY.md) · [Database](docs/DATABASE_SETUP.md) ·
  [Deployment](docs/DEPLOYMENT.md) · [Security](docs/SECURITY.md).
- Older reports in `docs/` (release checklist, release report, architecture plan, production
  readiness audit) are historical snapshots and carry a banner saying so.

---

## Stack actually in use

- **Python** `>=3.11` (3.14 in the reference environment). FastAPI + Uvicorn, Pydantic v2 /
  pydantic-settings, SQLAlchemy 2 (sync), Alembic, PyJWT, pwdlib (Argon2id), httpx, Pytest,
  Ruff.
- **SQLite** for local development, with portable column types (`Uuid`,
  `JSON().with_variant(JSONB)`), so a PostgreSQL `DATABASE_URL` works unchanged.
- **React 18**, TypeScript, Vite, Tailwind, TanStack Query, React Router, Recharts,
  lucide-react, react-hook-form.
- Frontend tests: **Vitest + Testing Library** (jsdom), run with `npm test`.

### LLM providers

`LLM_PROVIDER` accepts `mock`, `gemini`, `ollama` or `openai`. The default is `mock`: a
deterministic, offline provider that returns structured, evidence-derived analysis so the
whole pipeline runs (and is tested) without a key or network. Every call is recorded in the
`llm_usage` ledger with provider, model, token counts, latency, an estimated cost and an
accounting status (`priced`, `unpriced`, `zero_usage`, `failed`).

**Gemini** (`LLM_PROVIDER=gemini`) uses the public REST API (`generateContent`) over httpx:

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `LLM_API_KEY` | *(empty)* | Gemini API key from `aistudio.google.com/apikey`. Required when `LLM_PROVIDER=gemini`; production refuses to boot without it. |
| `LLM_MODEL` | `gemini-3.8-flash` | Free-tier eligible model. |
| `LLM_TIMEOUT_SECONDS` | `60` | Per-request timeout. |
| `LLM_MAX_RETRIES` | `2` | Retry budget on transient failures. |
| `LLM_MAX_OUTPUT_TOKENS` | `1200` | Hard ceiling per completion. |

The key travels in the `x-goog-api-key` header, never in the URL, and is redacted from logs
and findings. Gemini thinking parts are excluded so they cannot corrupt structured JSON.
`ollama` talks to a local server and needs no key. `openai` uses the Responses API with
`OPENAI_API_KEY`.

> **Data privacy:** Gemini's free tier may use prompts and outputs to improve Google's
> products. Point AgentOPS at synthetic/demo repositories only — never real customer code,
> confidential data, credentials or personal data. The paid tier is not subject to this
> data use.

Failure policy: transient errors (rate limit, timeout, network) are retried with exponential
backoff, then the investigation degrades to its deterministic evidence-derived payload and
is labelled as degraded — never silent. Misconfiguration (missing/invalid key) raises
`LLMConfigurationError` and fails the request rather than disguising it as model output.
`GET /api/v1/code/capabilities` reports provider/model/capability flags only.

---

## Tests and lint

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest              # in-memory SQLite suite (addopts already include -q)
.\.venv\Scripts\python.exe -m ruff check app tests # lint (line length 110)

cd ..\frontend
npm test              # Vitest: API, components, navigation, scan detail, RBAC, cost accounting
npx tsc --noEmit      # type check
npm run build         # tsc -b && vite build -> dist/
```

`tests/test_api_smoke.py` is the UI contract check: it calls every read endpoint the React
client uses as an authenticated Developer and as an Admin, and asserts the envelope shape
(`items`, `total`, `page`, `page_size`, `pages` for pages; `code`, `message`, `details`,
`request_id` for errors). `tests/test_audit.py` covers the append-only trail and the LLM
usage ledger; `tests/test_remediation.py` covers the safety rules around high-risk domains
and human approval.

Ruff is the formatter-agnostic linter here: `ruff format` is intentionally **not** used
(it would rewrite the whole repository), so do not run it.

---

## API surface (v1)

Everything except `/health` is under `/api/v1`. Auth is a bearer token. Read endpoints
require an authenticated user; operator mutations require Developer (`engineer`) or Admin;
admin-only endpoints are noted.

```
GET  /health                                root liveness probe
GET  /api/v1/health                         API liveness probe
GET  /api/v1/health/ready                   database + LLM readiness, 503 when degraded

POST /api/v1/auth/register|login            token issuance (rate limited); register accepts
                                            an invitation `invite_token`, login accepts an
                                            `organization` slug when an email exists in several
POST /api/v1/auth/logout                    revokes every issued token
GET|PATCH /api/v1/auth/me                   profile
POST /api/v1/auth/change-password           re-issues a token
GET  /api/v1/auth/config                    public: password policy, provider name

GET|POST /api/v1/users                      admin: list, create account
GET  /api/v1/users/assignable               Developer+: users available for assignment
PATCH /api/v1/users/{id}/role|active        admin only, last-admin guard, no self-role change

POST /api/v1/organizations                  provision an org + its admin account (gated)
GET|POST /api/v1/organizations/invites      admin: pending invitations, invite a teammate
DELETE /api/v1/organizations/invites/{id}   admin: revoke a pending invitation

GET  /api/v1/audit                          admin: append-only trail (filters incl. q)
GET  /api/v1/audit/summary                  admin: volume and top actions
GET  /api/v1/audit/usage                    admin: model usage ledger
GET  /api/v1/audit/usage/summary            admin: tokens, cost, failures per agent

GET  /api/v1/code/summary|trend|capabilities|audit-modules|scanners
GET  /api/v1/code/settings                  admin: queue, sandbox, GitHub settings
GET|POST /api/v1/code/repositories          list; register (admin)
GET|PATCH /api/v1/code/repositories/{id}    detail; update (admin)
POST /api/v1/code/repositories/{id}/disconnect  admin
POST /api/v1/code/repositories/{id}/scans   queue a scan (Developer+)
POST /api/v1/code/website-test              SSRF-guarded website probe
GET  /api/v1/code/scans                     history; /{id} detail; POST /{id}/cancel
GET  /api/v1/code/scans/{id}/artifacts      artifacts recorded for a scan
GET  /api/v1/code/artifacts/{id}            download a stored artifact
GET  /api/v1/code/findings                  filters: q, repo, severity, status, kind...
GET|PATCH /api/v1/code/findings/{id}        detail; triage, assignment (Developer+)
POST /api/v1/code/findings/bulk             bulk update (Developer+)
GET|POST /api/v1/code/findings/{id}/comments
POST /api/v1/code/findings/{id}/investigate  AI or deterministic investigation (Developer+)
GET|POST /api/v1/code/findings/{id}/fix-proposals  fix proposals (Developer+ to create)
GET|POST /api/v1/code/findings/{id}/patches, /source-verification, /developer-prompt
GET  /api/v1/code/investigations            org-wide investigation list
GET  /api/v1/code/patches                   list; /{id} detail
POST /api/v1/code/patches/{id}/validate|decision|pull-request  (Developer+, human approval)
GET  /api/v1/code/pull-requests             tracked PRs; /{id}
GET  /api/v1/code/audit                     org audit trail (filters incl. q)
GET  /api/v1/code/reports/audit             final audit report for the organization
GET  /api/v1/code/github/status|installations[...]  admin: status, connect, list, revoke
GET  /api/v1/code/github/installations/{id}/repositories  discover
POST /api/v1/code/github/installations/{id}/sync          import selected repos
POST /api/v1/code/github/installations/{id}/test          verify credentials
GET  /api/v1/code/github/callback           install redirect (public, signed one-time state)
POST /api/v1/code/github/webhook            public; HMAC-verified, delivery-deduplicated
```

Errors always use one envelope:

```json
{"error": {"code": "conflict", "message": "...", "details": {}, "request_id": "..."}}
```

---

## Navigation

The sidebar has exactly six destinations:

| Destination | Route | Purpose |
| ----------- | ----- | ------- |
| Dashboard | `/` | Portfolio KPIs, trend and pending approvals from real data. |
| Projects | `/code/repositories` | Repositories, their scans and findings. |
| Analysis | `/code/audit` | Guided audit workflow, scan launcher/history, website audit, audit modules and final audit report. |
| Findings & Fixes | `/code/findings` | Findings, investigations, fix proposals, approvals and pull requests. |
| Integrations | `/code/connections` | GitHub App and provider connections. |
| Settings | `/settings` | Profile, people & roles (admin), audit trail (admin), code settings (admin). |

Admin-only pages (`/users`, `/audit`, `/code/github`, `/code/settings`) are reachable from
Settings/Integrations and guarded both in the UI and on the server. Retired bookmarks
(`/code`, `/code/health`, `/code/validation`, `/code/reports`) redirect to the surviving
destination.

---

## Architecture

```
models -> repositories (all SQL) -> services (all rules) -> endpoints (HTTP only)
                                        |
                                        +-> scanners / worker / llm providers
```

- **Layering.** Endpoints parse and authorise; services own the rules; repositories own
  the SQL.
- **Tenant isolation.** Every query filters on `organization_id`. A mismatch returns
  **404, never 403**, so one tenant cannot probe another's identifiers.
- **Human approval is a server rule.** Approvals are immutable, self-approval is refused,
  high-risk domains require manual review, and the untested-approval acknowledgement is
  persisted with the decision.
- **Append-only audit.** Every meaningful mutation writes an `AuditEvent` in the same
  transaction. `AuditEvent` has no update or delete path; the API is admin-only.
- **Worker queue.** Lease/claim with recovery of expired leases, dedupe keys released on
  terminal states, and `blocked` as an explicit terminal state for unavailable sandboxes.
- **Frontend state.** One typed `api` object, one TanStack Query per screen, tokens in
  `localStorage`, and a single `request()` choke point that converts the error envelope
  into a typed `ApiError`. The UI hides what a role cannot do; the server still enforces it.

## Security model

- **Passwords** — Argon2id via pwdlib; policy enforced server-side; login rate-limited and
  locked out after repeated failures.
- **Tokens** — bearer JWT with a `token_version` claim, so logout revokes tokens that are
  still cryptographically valid.
- **RBAC** — `require_roles()` dependency on the server (`AdminUser`, `OperatorUser`).
  Admin-only endpoints cover user/role administration, audit trail, repository registration,
  GitHub App management and code settings.
- **Untrusted repository content** — never executed on the API host; prompt content is
  delimited as untrusted data; findings in secret categories are redacted before storage.
- **SSRF** — website audits and provider probes validate every target and redirect hop,
  refusing private/loopback/metadata addresses unless explicitly allowlisted.
- **GitHub App** — installation tokens are minted per request and never persisted; install
  state is a signed one-time JWT; webhooks verify `X-Hub-Signature-256` over the raw body
  and deduplicate `X-GitHub-Delivery`.
- **Hardening** — CORS from config, request IDs on every response, security headers plus a
  locked-down CSP on `/api/*`, uniform error envelope that never leaks stack traces.

## Layout

```
backend/
  app/
    api/            deps + v1 endpoints (auth, users, organizations, audit, code, health)
    core/           config, errors, logging, security, rate limit, ssrf, redaction
    db/             base, models, session
    llm/            provider abstraction (mock | gemini | ollama | openai)
    middleware/     request-id, access log, security headers
    repositories/   SQL only
    schemas/        Pydantic request/response models
    scanners/       scanner registry, normalizers, demo fixtures, detect, ingest + dedupe
    seed/           demo organization, roles and two accounts
    services/       business rules (code findings, repositories, audit, reports, users, ...)
    worker/         scan worker entry point (lease/claim queue)
  migrations/       Alembic
  tests/            pytest suite
frontend/
  src/
    app/            AuthProvider, AppShell (nav, topbar, guards)
    components/     design-system kit + code components
    lib/            typed api client, types, formatters
    pages/          one file per screen
```

## Troubleshooting

| Symptom | Cause and fix |
| ------- | ------------- |
| `404` on newer routes | An older uvicorn process is still bound to `:8000`, serving a stale build of the app. Stop it (`Get-NetTCPConnection -LocalPort 8000`) and start uvicorn again. |
| `ModuleNotFoundError: fastapi` | You are on the system Python. Use `.\.venv\Scripts\python.exe`, or activate `.venv` first. |
| Frontend shows 401 on load | The token was issued before a logout or a `token_version` bump. Sign in again. |
| `CORS` error in the browser | You are calling `:8000` from `:5173` directly. Use the dev proxy (`npm run dev`) or add the origin to `CORS_ORIGINS` as a JSON array (`["http://localhost:5173"]`). |
| Scan stays `queued` | The scan worker is not running. Start `.\.venv\Scripts\python.exe -m app.worker.scan_worker --interval 2`. |
| Scan is `blocked` with `sandbox_not_configured` | Working as designed. Real repository scans need a provisioned sandbox runner (`docs/SANDBOX_SECURITY.md`); demo repositories replay labelled fixtures. |
| Fix proposal is blocked | High-risk domain (auth, payments, database, infrastructure, security) or manual investigation required. Review and fix manually. |
| `alembic upgrade head` fails on PostgreSQL | `DATABASE_URL` must use `postgresql+psycopg://`. SQLite is the default for a reason. |

## Known limitations

- **Sandbox execution is blocked until a runner is configured.** Demo repositories replay
  recorded fixtures and are labelled `is_demo`; real scans are recorded `blocked`, never
  faked.
- **The GitHub App needs operator credentials** (`docs/GITHUB_APP_SETUP.md`). Without them
  the status endpoint reports `configured=false` and pull requests are recorded `blocked`.
- **Patch validation is static in this build**; executed repository tests require the
  sandbox runner. Approving a partial validation requires an explicit acknowledgement.
- **No auto-merge or auto-deploy** exists, by design.
- **LLM investigations default to the deterministic provider**; Gemini requires an API key
  and free-tier data-use caveats apply.
- **Live provider paths and real GitHub integration are not exercised by the offline test
  suite** — they are contract-tested with mocks and must be smoke-tested after credentials
  are provisioned.

## Submission instructions

**Final submission package**

- **GitHub repository:** <https://github.com/VenkatDev-21/AgentOPS> (production branch `main`)
- **Final submission commit:** `7e6145093d7e51c18cabd99a604250f8ed961d0e` (`chore: finalize cleaned AgentOPS release for submission`)
- **ZIP package:** `C:\Users\VasuDev\OneDrive\Desktop\AgentOPS_Final_Submission.zip` (saved outside the repository)

1. **Local run (from a clean checkout)** — follow *Quick start* above:
   - Backend: `cd backend`, `.\.venv\Scripts\python.exe -m alembic upgrade head` (required
     if you reuse an existing `backend/agentops.db`), then
     `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.
   - Worker (separate terminal, same venv):
     `.\.venv\Scripts\python.exe -m app.worker.scan_worker --interval 2`.
   - Frontend (separate terminal): `cd frontend`, `npm run dev -- --host 127.0.0.1 --port 5173`.
   - Open <http://127.0.0.1:5173> and sign in with the verified demo accounts in
     *Demo accounts* above (Admin `admin@agentops.dev` / `Admin@12345`, Developer
     `engineer@agentops.dev` / `Engineer@12345`).
2. **Seeded data** — the repository's pre-existing `backend/agentops.db` (gitignored) already
   contains the demo organization, the two accounts above, 2 repositories, 3 scans and 12
   findings. Running `python -m app.seed` on a fresh database creates the same demo accounts.
3. **External integrations** — GitHub App, the sandbox runner and Gemini are **not configured**
   in this environment; the API reports this honestly (`configured=false` /
   `sandbox_execution=false`, real scans recorded `blocked`). Configure them per
   [GitHub App](docs/GITHUB_APP_SETUP.md), [Sandbox](docs/SANDBOX_SECURITY.md) and
   `LLM_PROVIDER=gemini` if required; never fake a successful scan.
4. **Deployments (verified 2026-12-18)** — frontend <https://agentops-intelligence.vercel.app/>
   and API <https://agentops-intelligence-api.onrender.com/health> are live (200). Vercel
   reports the production deployment `READY` for commit `7e6145093d7e51c18cabd99a604250f8ed961d0e`;
   Render restarted healthy with `database=ok` after the push (free tier sleeps when idle, so the
   first request can take up to ~1 minute). CORS allows the exact Vercel origin. Production has
   `demo_mode=false`, so the local demo credentials are refused there; signing in to the
   production deployment requires its Render bootstrap admin credentials (not stored in this
   repository).
5. **Checks** — run the commands in *Tests and lint* above. Full verification evidence and
   remaining blockers are recorded in [docs/FINAL_SUBMISSION_REPORT.md](docs/FINAL_SUBMISSION_REPORT.md).
