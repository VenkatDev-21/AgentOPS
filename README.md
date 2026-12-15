# AgentOps Intelligence

> **Investigate Faster. Resolve Smarter. Operate Confidently.**

An incident-response platform where a seven-agent LangGraph workflow investigates an
incident, proposes a remediation plan, waits for a named human to approve it, executes
the plan against a **simulated** environment, verifies the outcome and writes the report.

This is a response workflow, not a chat. Every step persists its inputs, outputs, tools
and evidence, so a reviewer can replay the reasoning and an auditor can prove who
approved what.

The same platform now carries **Code Intelligence**: GitHub-connected repositories, a
scan queue with an isolated-execution gate, a deduplicating findings engine, AI
investigations and a human-gated patch pipeline that ends in real pull requests — every
step honest about what the deployment can actually do.

- **Backend** — FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, LangGraph, Pytest
- **Frontend** — React 18 + TypeScript + Vite, Tailwind, Recharts, TanStack Query
- **Defaults to offline** — deterministic mock LLM, no API key, no network egress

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
python -m app.seed                   # demo organization, roles and three accounts
uvicorn app.main:app --reload        # http://127.0.0.1:8000/docs

# second terminal, same venv: the scan worker for Code Intelligence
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
| Admin | `admin@agentops.dev` | `Admin@12345` | everything, including the audit trail and user roles |
| Engineer | `engineer@agentops.dev` | `Engineer@12345` | investigate, approve remediation, resolve incidents |
| Viewer | `viewer@agentops.dev` | `Viewer@12345` | read-only |

These exist only in a database seeded by `python -m app.seed`. The seed refuses to run
when `APP_ENV=production`, so a production database has no default credentials at all.
The `/login` screen lists them only in a development build: `npm run dev` shows the
panel, while `npm run build` (and therefore the Docker image) compiles the account list
and its passwords out of the bundle. A deliberate demo image can opt back in with
`docker compose build --build-arg VITE_DEMO_ACCOUNTS=true frontend` — do not do that for
an image other people can reach.

### 4. Docker (PostgreSQL + API + nginx)

```powershell
Copy-Item .env.example .env          # next to docker-compose.yml
docker compose up --build            # http://localhost:8080
```

`docker compose` runs PostgreSQL 16, the API (migrations applied by
`backend/docker-entrypoint.sh`), the scan worker and an nginx image serving the built SPA
with `/api` proxied to the backend. The stack was brought up locally and all four
containers report healthy: `backend` and `frontend` from their image health checks, `db`
from `pg_isready`, and `worker` from a process check because it never serves HTTP. A real
deployment still needs its own smoke test.

---

## Status

All operational phases are implemented, and the Code Intelligence extension (GitHub
repositories → scans → findings → AI investigation → human-approved patches → pull
requests) is implemented end to end. Backend: 267 tests passing, 1 skipped (the opt-in
live OpenAI smoke test), Ruff clean. Frontend: `tsc -b && vite build` passes with
TypeScript `strict` and `noUnusedLocals`, plus a Vitest suite (20 tests across 5 files).
`alembic upgrade head` applied cleanly to a fresh database
(head `a3f8c1d92e47`).

The production-readiness audit (`docs/FINAL_PRODUCTION_READINESS_AUDIT.md`) is closed
against findings F1–F8: terminal-job dedupe no longer collides, GitHub installation callbacks
are bound to one-time server-side state and an installation already claimed by another
organization is refused, invitations and org-aware login make multi-organization
deployments workable, the rate limiter has a Redis backend, scanner artifacts are stored
with retention, secret-category findings are redacted before persistence, scan completion
is audited, and scan history paginates without O(repos) maps.

The sandbox runner client now exists and is contract-tested against a mock runner over
HTTP; what is still missing is an operator-provisioned runner host (see
`docs/SANDBOX_SECURITY.md`). Two capabilities remain deliberately not live and say so in
the UI: the GitHub App needs real credentials (`docs/GITHUB_APP_SETUP.md`), and sandbox
scan execution needs that runner. Until then demo repositories can replay recorded
fixtures and sandbox scans are recorded `blocked` — never faked.

Categorized detail: `docs/IMPLEMENTATION_STATUS.md`. Setup guides:
[GitHub App](docs/GITHUB_APP_SETUP.md) · [Scanners](docs/SCANNER_CONFIGURATION.md) ·
[Worker](docs/WORKER_SETUP.md) · [Sandbox](docs/SANDBOX_SECURITY.md) ·
[Database](docs/DATABASE_SETUP.md) · [Deployment](docs/DEPLOYMENT.md) ·
[Render + Vercel deployment](docs/RENDER_DEPLOYMENT.md) · [Security](docs/SECURITY.md).

| Phase | Scope | State |
| ----- | ----- | ----- |
| 0 | Tooling, repository skeleton | Done |
| 1 | FastAPI app factory, config, logging, health | Done |
| 2 | 23 SQLAlchemy tables, Alembic migrations, repositories | Done |
| 3 | JWT auth, Argon2id passwords, RBAC, user admin | Done |
| 4 | Service registry, dependency graph, incidents, alerts | Done |
| 5 | Log upload, parsing, redaction, search | Done |
| 6 | Dashboard metrics API | Done |
| 7-8 | React frontend, design system, API wiring | Done |
| 9-10 | LLM abstraction, knowledge base + RAG | Done |
| 11-12 | Seven agents, LangGraph orchestration with checkpoints | Done |
| 13-14 | Approvals, simulated remediation, verification, reports, audit | Done |
| 15-16 | Service map, analytics, hardening, tests | Done |
| 17-18 | Deployment config, docs, final verification | Done |
| CI-1 | Code schema, repositories, scan queue, findings engine + dedupe | Done |
| CI-2 | GitHub App client, install callback, verified webhooks, discovery/sync | Done (live connection needs credentials) |
| CI-3 | Investigations, patch proposals, validation, approvals, PR records | Done |
| CI-4 | Code Intelligence frontend (19 routes) + Vitest suite | Done |
| CI-5 | Setup docs + categorized implementation status | Done |
| CI-6 | Audit remediation: dedupe fix, install-state nonces, invites/multi-org login, Redis limiter, artifact store, snippet redaction, scan audit events, sandbox runner client | Done (runner host still external) |

---

## Stack actually in use

- **Python 3.14.5** (the spec allows a compatible supported version; 3.12 is not
  installed on this machine). `requires-python = ">=3.11"`.
- FastAPI + Uvicorn, Pydantic v2 / pydantic-settings, SQLAlchemy 2 (sync), Alembic,
  PyJWT, pwdlib (Argon2id), httpx, ReportLab, LangGraph + LangChain, Pytest, Ruff.
- **SQLite** for local development, with portable column types (`Uuid`,
  `JSON().with_variant(JSONB)`), so a PostgreSQL `DATABASE_URL` works unchanged.
- **Node 26 / npm 11**, React 18, TypeScript 5.5, Vite 5, Tailwind 3.4,
  TanStack Query 5, React Router 6, Recharts 2, lucide-react, react-hook-form.
- Frontend tests: **Vitest 2 + Testing Library** (jsdom), run with `npm test`.

### LLM providers

`LLM_PROVIDER` accepts `mock`, `openai`, `gemini` or `ollama`. The default is `mock`: a
deterministic, offline provider that returns structured, plausible analysis so the whole
pipeline — agents, RAG, approvals, reports — runs (and is tested) without a key or
network. The provider is behind one interface (`app/llm/`), so swapping it never touches
agent code. Every call is recorded in the `llm_usage` ledger with provider, model, token
counts, latency and an estimated cost (`LLMUsageRecord`).

**OpenAI** uses the official SDK and the Responses API (`client.responses.create`,
stateless with `store=False`, JSON output mode):

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `OPENAI_API_KEY` | *(empty)* | Required when `LLM_PROVIDER=openai`. Production refuses to boot without it. |
| `OPENAI_MODEL` | `gpt-4.1-mini` | Any Responses-capable model. |
| `OPENAI_TIMEOUT_SECONDS` | `60` | Per-request timeout. |
| `OPENAI_BASE_URL` | *(empty)* | Optional gateway/self-hosted override. |
| `LLM_MAX_OUTPUT_TOKENS` | `1200` | Hard cap on `max_output_tokens` per call. |

Costs assume published OpenAI list prices for `gpt-4.1-mini`, `gpt-4.1`, `gpt-4o-mini`
and `gpt-4o`; an unknown model records `0.00` rather than guessing.

**Gemini** talks to the public REST API (`generateContent`) over httpx and is the
recommended zero-cost provider for local development, because `gemini-3.8-flash`
is free of charge on the Gemini free tier (verified against
`ai.google.dev/gemini-api/docs/pricing`):

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `LLM_API_KEY` | *(empty)* | Gemini API key from `aistudio.google.com/apikey`. Required when `LLM_PROVIDER=gemini`; production refuses to boot without it. |
| `LLM_MODEL` | `gemini-3.8-flash` | Free-tier eligible. Alternatives: `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-4-hydrogen`. |
| `LLM_TIMEOUT_SECONDS` | `60` | Per-request timeout. |

The key travels in the `x-goog-api-key` header, never in the URL, and is redacted
if it ever appears in a log or finding. Gemini 3.x thinking parts are excluded
from the answer so they cannot corrupt structured JSON. The free-tier model is
deliberately unpriced in the usage ledger (records `0.00`) — add a `_PRICES`
entry in `app/llm/client.py` only if you move to paid billing. `ollama` talks to
a local server and needs no key.

> **Data privacy:** Gemini's free tier may use prompts and outputs to improve
> Google's products. Point AgentOPS at synthetic/demo incidents only — never
> real customer incidents, confidential logs, credentials or personal data.
> The paid tier is not subject to this data use.

Live-verified on 2026-12-12 with synthetic data: one four-agent investigation on
`gemini-3.8-flash` completed 4/4 steps with 3,486 prompt / 1,055 completion
tokens, zero retries and no errors (`.audit/GEMINI_LIVE_VERIFICATION_REPORT.md`).
The edge proxy's `/api/` timeout is 900s because a real run takes ~2.5 minutes;
the previous 120s cap returned 504 for runs the backend finished.

Failure policy: retries live in `LLMProvider.complete` (SDK retries are disabled so the
attempt count is never multiplied). Rate limits, timeouts and network errors are retried
with exponential backoff; when the budget is exhausted the agent degrades to its
deterministic evidence-derived payload, marks the step `llm_degraded` and the run gains
an `agent_degraded` timeline event — degradation is never silent. Misconfiguration
(missing/invalid key, unknown model) raises `LLMConfigurationError`, is never retried,
and fails the run instead of disguising it as deterministic output. Keys are redacted
from logs and findings, and the provider status endpoint
(`GET /api/v1/investigations/catalog`) reports provider/model/capability flags only.

---

## Tests and lint

```powershell
cd backend
.\\.venv\\Scripts\\python.exe -m pytest          # 267 tests, 1 skipped, in-memory SQLite
.\.venv\Scripts\python.exe -m ruff check app tests # lint (line length 110)

cd ..\frontend
npm test              # 20 Vitest tests (5 files): API, components, scan detail, RBAC, nav
```

The suite drives the real thing over HTTP: it uploads logs, creates an incident, starts a
run, approves the pending approvals, lets execution and verification complete, then
checks the generated report — including the PDF render (`%PDF` magic bytes) and CSV
sections. Nothing is stubbed at the API boundary; only the LLM is deterministic.

`tests/test_api_smoke.py` is the UI contract check: it calls every read endpoint the React
client uses as each of the three roles and asserts the envelope shape (`items`, `total`,
`page`, `page_size`, `pages` for pages; `code`, `message`, `details`, `request_id` for
errors). Rename a route or tighten a role and that file fails before the UI does.

Ruff is the formatter-agnostic linter here: `ruff format` is intentionally **not** used
(it would rewrite the whole repository), so do not run it.

### Frontend build

```powershell
cd frontend
npm install
npm run build        # tsc -b && vite build  ->  dist/
```

The build fails on unused locals or parameters; that is enforced on purpose.

---

## API surface (v1)

Everything except `/health` is under `/api/v1`. Auth is a bearer token.

```
GET  /health                                liveness
GET  /api/v1/health/ready                   database + LLM readiness, 503 when degraded

POST /api/v1/auth/register|login            token issuance (rate limited); register accepts
                                            an invitation `invite_token`, login accepts an
                                            `organization` slug when an email exists in several
POST /api/v1/auth/logout                    revokes every issued token
GET  /api/v1/auth/me                        profile; PATCH to update
POST /api/v1/auth/change-password           re-issues a token
GET  /api/v1/auth/config                    public: password policy, provider name

GET  /api/v1/users                          filters: q, role, is_active
GET  /api/v1/users/assignable               users an incident can be assigned to
PATCH /api/v1/users/{id}/role|active        admin only, last-admin guard

POST /api/v1/organizations                  provision an org + its admin account (gated)
GET|POST /api/v1/organizations/invites      admin: pending invitations, invite a teammate
DELETE /api/v1/organizations/invites/{id}   admin: revoke a pending invitation

GET  /api/v1/dashboard/summary              KPIs for a window (real DB numbers)
GET  /api/v1/dashboard/trend                incident/log time series
GET  /api/v1/dashboard/breakdowns           severity, status, service splits
GET  /api/v1/dashboard/agents               per-agent run economics
GET  /api/v1/dashboard/logs                 log ingestion + level mix

GET|POST /api/v1/incidents                  filters: q, status, severity, service, ...
GET|PATCH /api/v1/incidents/{id}            detail incl. timeline and alerts
POST /api/v1/incidents/{id}/acknowledge|resolve|close|reopen|investigate
GET  /api/v1/incidents/{id}/timeline        POST /notes appends a note

GET|POST /api/v1/services                   registry
GET|PATCH|DELETE /api/v1/services/{id}
POST /api/v1/services/{id}/health-check     SSRF-guarded, redirects refused
GET  /api/v1/services/{id}/impact           blast radius (reverse BFS)
GET|POST /api/v1/services/dependencies      cycle-safe; DELETE /{id}
GET  /api/v1/services/graph                 nodes, edges, detected cycles, layers

POST /api/v1/logs/upload                    TXT/LOG/JSON/CSV, validated + redacted
GET  /api/v1/logs/events                    full-text search with level/service/time filters
GET  /api/v1/logs/sources                   upload history; DELETE /{id}
GET  /api/v1/logs/stats|services            ingestion and per-service log counts

GET|POST /api/v1/knowledge/documents        knowledge base; DELETE /{id}
GET  /api/v1/knowledge/documents/{id}/chunks
POST /api/v1/knowledge/search               hybrid retrieval
GET  /api/v1/knowledge/stats

GET|POST /api/v1/investigations             start a run; list runs
GET  /api/v1/investigations/catalog         the seven agents + active provider
GET  /api/v1/investigations/{id}            steps, evidence, outputs, checkpoint
POST /api/v1/investigations/{id}/resume|cancel

GET  /api/v1/approvals                      decision history
GET  /api/v1/approvals/queue                what is waiting on me
GET  /api/v1/approvals/{id}
POST /api/v1/approvals/{id}/decide          approve | reject | request_changes

GET  /api/v1/remediation/catalog            the seven allowed action types
GET  /api/v1/remediation/plans              list; /{id} detail
POST /api/v1/remediation/plans/{id}/actions/{action_id}/execute   simulated
POST /api/v1/remediation/plans/{id}/cancel
GET  /api/v1/remediation/executions

GET|POST /api/v1/reports                    generate (derived from facts, not a new prompt)
GET  /api/v1/reports/latest?incident_id=    latest for an incident
GET  /api/v1/reports/{id}
GET  /api/v1/reports/{id}/download?format=pdf|csv|md

GET  /api/v1/audit                          append-only trail (admin only)
GET  /api/v1/audit/summary                  top actions, available actions
GET  /api/v1/audit/usage                    model usage ledger
GET  /api/v1/audit/usage/summary            tokens, cost, failures per agent

GET|POST /api/v1/alerts                     ingest (deduplicated); PATCH /{id}

GET  /api/v1/code/summary|trend|capabilities|scanners   overview, honesty, catalog
GET  /api/v1/code/settings                  admin: queue, sandbox, GitHub settings
GET|POST /api/v1/code/repositories          register (admin), list; /{id} detail, /disconnect
POST /api/v1/code/repositories/{id}/scans   queue a scan (engineer+)
GET  /api/v1/code/scans                     history; /{id} detail; POST /{id}/cancel
GET  /api/v1/code/scans/{id}/artifacts      artifacts recorded for a scan
GET  /api/v1/code/artifacts/{id}            download a stored artifact
GET  /api/v1/code/findings                  filters: q, repo, severity, status, kind...
GET|PATCH /api/v1/code/findings/{id}        triage, assignment; POST bulk; comments
POST /api/v1/code/findings/{id}/investigate  AI investigation (provider labelled)
GET  /api/v1/code/investigations            org-wide investigation list
GET  /api/v1/code/patches                   proposals; POST /{id}/validate, /{id}/decide
POST /api/v1/code/patches/{id}/pull-request  open a PR for an approved patch
GET  /api/v1/code/pull-requests             tracked PRs; /{id}
GET  /api/v1/code/audit                     code audit trail (admin)
GET|POST|DELETE /api/v1/code/github/installations[...]   admin: connect, list, revoke
GET  /api/v1/code/github/installations/{id}/repositories  discover
POST /api/v1/code/github/installations/{id}/sync          import selected repos
GET  /api/v1/code/github/callback           install redirect (public, signed state)
POST /api/v1/code/github/webhook            public; HMAC-verified, delivery-deduplicated
```

Errors always use one envelope:

```json
{"error": {"code": "conflict", "message": "...", "details": {}, "request_id": "..."}}
```

---

## What each screen does

| Screen | Purpose |
| ------ | ------- |
| Dashboard | KPIs, trend, severity mix, agent economics, active incidents, service health, top error services. Numbers come from the database — nothing is decorative. |
| Incidents | Filterable queue; create, acknowledge, investigate, resolve, close, reopen. Detail view carries the immutable timeline. |
| Investigations | The agent catalog and every run. Detail shows the pipeline, per-step JSON output, tool usage and the evidence trail. |
| Approvals | The human gate. Approve, reject or request changes with a reason; the run resumes only when nothing is pending. |
| Remediation | The plan, its actions and their simulated executions. Executions are one-shot and idempotent. |
| Logs | Upload (TXT/LOG/JSON/CSV), see what redaction removed, then search events by level, service and time. |
| Services / Service map | Registry, health checks, dependency edges, computed layers and blast radius for any node. |
| Knowledge | Documents, chunk counts and a retrieval probe showing which chunks an agent would have cited. |
| Reports | Generated artefacts with an inline markdown preview and guarded PDF/CSV/MD downloads. |
| Audit | Admin-only, append-only trail plus the model-usage ledger. |
| Code overview | Portfolio health across repositories: severity mix, 14-day trend, capability honesty strip. |
| Repositories · Scan center | Registration (admin), scan triggering with mode + scanner selection, job history, per-scan executions and blocked reasons. |
| Findings | Filterable explorer with bulk triage; detail with occurrences, timeline, comments, assignment, investigations and patch proposals. |
| Fix proposals · Validation · Approvals · PRs | Patch review with diffs, static validation evidence, one decision per approver, explicit untested-approval acknowledgement, PR tracking. |
| Code activity · Reports · GitHub App · Code settings | Audit trail, portfolio report, admin-only GitHub connection and runtime configuration views. |

---

## Architecture

```
models -> repositories (all SQL) -> services (all rules) -> endpoints (HTTP only)
                                        |
                                        +-> agents -> graphs -> tools
```

- **Layering.** Endpoints parse and authorise; services own the rules; repositories own
  the SQL. Nothing else imports the ORM session.
- **Tenant isolation.** Every query filters on `organization_id`. A mismatch returns
  **404, never 403**, so one tenant cannot probe another's identifiers.
- **Incident state machine.** `ALLOWED_TRANSITIONS` in
  `app/services/incident_service.py` is the only place a status change is authorised.
  Illegal jumps return 409 with the allowed set.
- **Append-only history.** Every incident mutation writes a timeline entry and an audit
  record in the same transaction. `AuditEvent` has no update or delete path.
- **Orchestration.** A LangGraph `StateGraph` runs intake → investigation → root cause →
  remediation planning → **approval gate** → action → verification → reporting.
  Checkpoints are written to `agent_runs.checkpoint`, so resuming skips completed nodes
  instead of re-running them, even after an API restart.
- **Reports are derived, not re-generated.** The report service assembles the markdown
  from the persisted run, plan, executions, timeline and evidence — a model is never asked
  to restate what happened. PDF (ReportLab) and CSV are rendered from that artefact.
- **Graph algorithms.** BFS for dependencies and blast radius, BFS shortest path for cycle
  prevention, iterative DFS for cycle detection, Kahn topological order and layering
  (`app/algorithms/graph.py`). All O(V + E).
- **Frontend state.** One typed `api` object, one TanStack Query per screen, tokens in
  `localStorage`, and a single `request()` choke point that converts the error envelope
  into a typed `ApiError`. The UI hides what a role cannot do; the server still enforces it.

## Security model

- **Passwords** — Argon2id via pwdlib; policy enforced server-side.
- **Tokens** — bearer JWT with a `token_version` claim, so logout revokes tokens that are
  still cryptographically valid.
- **RBAC** — `require_roles()` dependency on the server. The audit trail is admin-only;
  approving or executing remediation needs engineer or above.
- **Uploads** — extension, MIME and size validated; parsed in memory; raw files are not
  kept on disk. Log lines are redacted (emails, tokens, keys, IPs) before storage.
- **SSRF** — health checks only reach hosts in `HEALTH_CHECK_ALLOWLIST`, refuse
  redirects, and are marked `is_simulated` when no endpoint is configured.
- **Prompt injection** — retrieved documents and log lines are passed as delimited data
  with an explicit instruction hierarchy; agent output is validated against a strict
  schema before it can influence a plan.
- **Sensitive operations** — nothing is executed from model text. The planner may only
  choose from a closed `ACTION_CATALOG` of seven action types, every plan needs a human
  approval that expires after 24 hours, and every execution is **simulated**.
- **Hardening** — strict CORS from config, request IDs on every response, security
  headers plus a locked-down CSP on `/api/*`, rate limiting on auth.

## Layout

```
backend/
  app/
    algorithms/     graph traversal helpers
    agents/         the seven agents, tool bindings and the LangGraph
                    workflow (orchestrator.py holds the StateGraph)
    api/            deps + v1 endpoints
    core/           config, errors, logging, security, rate limit, ssrf
    db/             base, models, session
    llm/            provider abstraction (mock | openai | gemini | ollama)
    middleware/     request-id, access log, security headers
    repositories/   SQL only
    schemas/        Pydantic request/response models
    seed/           demo organization, roles and accounts
    services/       business rules (incidents, logs, rag, plans, reports, audit, code)
    scanners/       scanner registry, normalizers, demo fixtures, ingest + dedupe
    worker/         scan worker entry point (lease/claim queue)
  migrations/       Alembic
  tests/            pytest suite
frontend/
  src/
    app/            AuthProvider, AppShell (nav, topbar, guards)
    components/     design-system kit + charts
    lib/            typed api client, types, formatters
    pages/          one file per screen
```

## Troubleshooting

| Symptom | Cause and fix |
| ------- | ------------- |
| `404` on `/dashboard/*` or other newer routes | An older uvicorn process is still bound to `:8000`, serving a stale build of the app. Stop it (`Get-NetTCPConnection -LocalPort 8000`) and start uvicorn again. |
| `ModuleNotFoundError: fastapi` | You are on the system Python. Use `.\.venv\Scripts\python.exe`, or activate `.venv` first. |
| Frontend shows 401 on load | The token was issued before a logout or a `token_version` bump. Sign in again. |
| `CORS` error in the browser | You are calling `:8000` from `:5173` directly. Use the dev proxy (`npm run dev`) or add the origin to `CORS_ORIGINS` as a JSON array (`["http://localhost:5173"]`). |
| Health check says `simulated` | No endpoint on the service, or its host is not in `HEALTH_CHECK_ALLOWLIST`. That is the SSRF guard working. |
| A run sits in `waiting_approval` | By design. Approve every pending item in Approvals; the run resumes when none remain. |
| `alembic upgrade head` fails on PostgreSQL | `DATABASE_URL` must use `postgresql+psycopg://`. SQLite is the default for a reason. |

## Known limitations

- Remediation is **simulated by design**. There is no connector that mutates a real
  system, and adding one is a deliberate out-of-scope change.
- The retrieval layer is a local hybrid scorer, not a vector database. It is deterministic
  and inspectable, which is what the demo and tests need.
- `docker compose up` has been exercised locally with all four containers healthy; the
  hosted Render + Vercel deployment still needs its own post-deploy smoke test
  (`docs/RENDER_DEPLOYMENT.md` §9).
- Code Intelligence runs on **demo fixtures or your sandbox**. Without a provisioned
  runner, sandbox scans are recorded `blocked` — the queue never fakes a scan.
- The GitHub App is fully implemented but **not connected**: creating the App and
  providing credentials is an operator step (`docs/GITHUB_APP_SETUP.md`).
- Patch validation is static in this build; test execution requires the sandbox runner.
