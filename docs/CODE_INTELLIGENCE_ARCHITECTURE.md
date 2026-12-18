# AgentOps Intelligence — Code Intelligence Architecture & Phase Plan

> **HISTORICAL DESIGN SNAPSHOT (superseded in part).** This document describes the
> architecture as planned while the legacy operational incident product (incidents, alerts,
> logs, services, knowledge base, simulated remediation, reports) still existed and while the
> `viewer` role was still present. Those surfaces and the `viewer` role have since been
> removed. AgentOPS is now a single application & deployment troubleshooting product with
> roles `admin` and `engineer` (displayed as Developer) and the six-item navigation
> (Dashboard, Projects, Analysis, Findings & Fixes, Integrations, Settings). For the current
> behaviour, endpoints and setup see `README.md` and `docs/SECURITY.md`. References below to
> the operational product, `/projects`, `/dashboard`, `viewer`, or the old test counts are
> kept only as historical context.

**Status:** Phases 2–10 implemented (see §15). Live GitHub connection and a real sandbox
runner host remain blocked on operator-provided credentials/infrastructure (§17, §19).
**Last verified:** 2026-12-14 against the working tree — backend 267 pytest tests
(1 skipped) + ruff clean; frontend `tsc -b && vite build` green plus 20 Vitest tests
(5 files); Alembic head `a3f8c1d92e47` applied to a fresh database.

This document is the working architecture contract for extending AgentOps Intelligence with
**Code Intelligence** while preserving the existing **Operational Intelligence** product.

It deliberately separates:

- **Verified facts** about the current codebase (section 2) — every claim below was checked in source.
- **Target design** (sections 4–13) — what must be built, and the security boundaries that are non-negotiable.
- **Roadmap** (sections 14–18) — the order of work, exit criteria, and what is blocked on you.

---

## 1. Scope and ground rules

The platform has two product areas that share identity, RBAC, tenancy and audit, but never share
execution trust:

| Area | Purpose | Trust level of inputs |
| --- | --- | --- |
| Operational Intelligence (existing) | Incidents, alerts, logs, services, AI investigation, approvals, simulated remediation, reports | Operator-supplied data (semi-trusted) |
| Code Intelligence (new) | GitHub repositories, scanning, findings, AI investigation, patch validation, PRs | **Untrusted source code and repository text** |

Ground rules carried over from the brief and enforced in the plan:

1. Never hardcode "6 repositories". Six is today's count; the model is repository-count independent.
2. Never execute repository code on the API host.
3. Never expose GitHub credentials to the browser, logs, or API responses.
4. Never auto-merge or auto-deploy.
5. Never claim a feature is done because a page exists — every item below carries a status.
6. Preserve the operational modules and their tests.

---

## 2. Verified state at the start (2026-12-04 baseline)

This section is the assessment snapshot taken before the extension was built; §19 and
`docs/IMPLEMENTATION_STATUS.md` describe the current state.

### 2.1 Stack

| Layer | What is actually implemented | Evidence |
| --- | --- | --- |
| API | FastAPI (sync endpoints), request-ID middleware, CORS allow-list, uniform error envelope, rate limiting | `backend/app/main.py`, `core/errors.py`, `core/rate_limit.py`, `middleware/request_context.py` |
| ORM / DB | SQLAlchemy 2.0 typed models, Alembic (2 migrations), SQLite dev default, PostgreSQL target | `db/models/*`, `migrations/versions/` |
| Auth | JWT HS256 + Argon2 hashes, role table, `token_version` session revocation, login lockout | `core/security.py`, `api/deps.py`, `services/auth_service.py` |
| RBAC | `admin` / `engineer` / `viewer`; `AdminUser`, `OperatorUser` dependencies; admin always passes | `api/deps.py` |
| Tenancy | `organization_id` on every business record; `ensure_same_org` returns 404 on cross-tenant probes | `db/models/*`, `api/deps.py` |
| Agent orchestration | **LangGraph `StateGraph`** with a real approval pause + resume, custom checkpoint persisted on `agent_runs.checkpoint` | `agents/orchestrator.py` |
| Agent execution mode | **Synchronous inside the HTTP request** (documented trade-off) | `services/investigation_service.py` header |
| LLM | Provider factory: `mock` (default), `gemini`, `ollama`; usage + cost recorded per run | `llm/factory.py`, `services/audit_query_service.py` |
| RAG | `KnowledgeDocument` / `KnowledgeChunk`, local hashing embedder (384-d), cosine retrieval | `llm/embeddings.py`, `services/knowledge_service.py` |
| Remediation | Plan → actions → approvals → simulated execution → verification → report | `agents/*`, `services/remediation_service.py` |
| Frontend | React 18 + Vite 5 + TS + Tailwind + TanStack Query + Recharts; role-themed shell and 3 role home screens | `frontend/src/**` |
| Ops | Dockerfiles, compose (Postgres + API + nginx), `/health` | `docker-compose.yml`, `app/main.py` |
| Tests | 91 backend tests (pytest), ruff clean; **no frontend test runner** | `backend/tests/`, `package.json` |
| Docs | Repo wiki exists; **no `docs/` architecture folder** | this file creates it |

### 2.2 What actually works (not just exists)

| Capability | Status | Note |
| --- | --- | --- |
| Login / logout / session revocation | FULLY IMPLEMENTED AND TESTED | 401/403 paths covered |
| Admin account creation, role change, activation | FULLY IMPLEMENTED AND TESTED | `POST /users`, `PATCH /users/{id}/role` |
| Incident lifecycle (open → ack → investigate → awaiting approval → remediating → verifying → resolved/closed) | FULLY IMPLEMENTED AND TESTED | state machine in `incident_service.py` |
| Log ingestion + parsing + evidence correlation | FULLY IMPLEMENTED AND TESTED | incident-linked evidence bypasses the time window by design |
| Service registry, dependencies, service map, SSRF-safe health checks | FULLY IMPLEMENTED AND TESTED | non-allow-listed hosts are simulated |
| 7-stage AI investigation with evidence, root cause, plan, approvals, verification, report | FULLY IMPLEMENTED AND TESTED | mock provider by default; the Gemini adapter is live-verified with synthetic data (2026-12-12); the Ollama adapter is untested live |
| Human approval gate + simulated action execution | FULLY IMPLEMENTED AND TESTED | execution cannot touch production |
| Reports (markdown + PDF) | FULLY IMPLEMENTED AND TESTED | reportlab |
| Audit trail + LLM usage/cost | FULLY IMPLEMENTED AND TESTED | |
| Dashboard analytics (org-scoped) | FULLY IMPLEMENTED AND TESTED | |
| Knowledge base + RAG | FULLY IMPLEMENTED AND TESTED | local embeddings, not a hosted vector DB |
| GitHub integration | **NOT IMPLEMENTED** | no client, no app, no webhook route |
| Repository / scan / findings / patch / PR domain | **NOT IMPLEMENTED** | no models, no migrations, no API |
| Background queue / workers | **NOT IMPLEMENTED** | no Redis, no Celery/RQ, no worker process |
| Sandboxed scan execution | **NOT IMPLEMENTED** | no container runner, no limits |
| Frontend automated tests | **NOT IMPLEMENTED** | no vitest/playwright config |

### 2.3 Defects found during assessment

| ID | Finding | Impact | Action |
| --- | --- | --- | --- |
| D1 | `langgraph` is imported (`agents/orchestrator.py`) and installed in the venv (0.3.34) but **missing from `requirements.txt`** | A clean install cannot start investigations | Fixed in this change |
| D2 | Agent orchestration runs synchronously in the request | Long scans/investigations would block workers; not viable for repository scans | Addressed by Phase 4 queue design |
| D3 | Default dev DB is SQLite | Multi-process workers + concurrent scans need PostgreSQL | Code Intelligence requires PostgreSQL |
| D4 | No object storage | Scan artifacts, patches and logs cannot live in the DB | Add S3-compatible storage in Phase 4 |
| D5 | Frontend has no test runner | "All UI elements functional" cannot be regression-protected | Add Vitest + Testing Library in Phase 9 |
| D6 | `docs/` did not exist | Architecture had no durable home | This document |

### 2.4 Frontend information architecture today

Routes: dashboard (role-aware), incidents, incident detail, investigations, approvals, logs, services,
service map, knowledge, reports, users, audit, login. Shell: sidebar + top bar with signed-in name and
designation; role accents (admin violet, engineer teal, viewer amber).

**Design direction conflict to resolve:** the master brief (§16) prohibits excessive glassmorphism,
decorative blobs and large rounded cards, while the current shell intentionally uses an aurora backdrop,
3D tilt cards and an orbital hero (just delivered at the user's request). Recommendation: keep the
experiential shell for the operational product, and build Code Intelligence screens in a denser,
stricter engineering style (flat surfaces, tables, diffs, no ambient animation). This is listed as
open decision **O4**.

---

## 3. Gap analysis for Code Intelligence

| Gap | Consequence if skipped |
| --- | --- |
| G1 No job queue | Scans cannot run reliably, retry, cancel, or report progress |
| G2 No sandbox | Running repo code on the API host is a remote-code-execution risk |
| G3 No GitHub App | No secure, least-privilege repository access |
| G4 No code-domain schema | Findings, scans, patches, PRs cannot be persisted or audited |
| G5 No scanner registry | Language support becomes hardcoded and unmaintainable |
| G6 No patch pipeline | Auto-fix would be unvalidated suggestion text |
| G7 No artifact storage | Large scanner output would pollute the database |
| G8 No frontend code area | No way to operate any of the above |
| G9 No frontend tests | UI workflows regress silently |
| G10 Undeclared LangGraph dependency | Non-reproducible installs |

---

## 4. Target architecture

```
                         ┌──────────────────────────────┐
        Browser ───────▶ │  React SPA (Vercel / nginx)   │
                         │  Operational + Code Intel UI  │
                         └──────────────┬───────────────┘
                                        │ HTTPS, JWT
                         ┌──────────────▼───────────────┐
                         │  FastAPI API (Render)        │
                         │  auth · RBAC · tenancy       │
                         │  reads/writes · audit        │
                         └───┬───────────┬──────────────┘
                             │           │ enqueue job
                 ┌───────────▼──┐    ┌───▼─────────────────────┐
                 │ PostgreSQL   │    │ Redis queue              │
                 │ system of    │    │ (scan / fix / pr jobs)   │
                 │ record       │    └───┬─────────────────────┘
                 └───────▲──────┘        │
                         │        ┌──────▼─────────────────────┐
                         │        │ Worker fleet (isolated VM) │
                         │        │ clone · run scanners ·     │
                         │        │ normalize · call agents ·  │
                         │        │ validate patches           │
                         │        └──────┬─────────────────────┘
                         │               │ launches (no docker socket on API)
                         │        ┌──────▼─────────────────────┐
                         │        │ Ephemeral sandbox container│
                         │        │ untrusted repo + scanners  │
                         │        │ CPU/mem/disk/time limits   │
                         │        │ egress restricted          │
                         │        └──────┬─────────────────────┘
                         │               │ artifacts (logs, SARIF, junit)
                         │        ┌──────▼─────────────────────┐
                         └────────┤ S3-compatible object store │
                                  └────────────────────────────┘
        GitHub ◀── App API ──── API (installation tokens)   GitHub ──webhooks──▶ API (verified)
```

Trust boundaries:

1. **API process** — trusted, holds credentials, never executes repository code.
2. **Worker process** — semi-trusted orchestrator; may clone and invoke the sandbox, holds short-lived
   GitHub installation tokens, cannot reach production secrets.
3. **Sandbox container** — untrusted; no host mounts, no Docker socket, no production network, no
   persistent identity.

---

## 5. Architectural decisions (ADRs)

| ADR | Decision | Rationale / rejected alternative |
| --- | --- | --- |
| ADR-001 | GitHub **App** with installation tokens; read-only repo permissions first, PR permission only when the fix workflow is enabled | Rejected: personal access tokens (broad, user-bound, leak-prone) |
| ADR-002 | **PostgreSQL** is the system of record for Code Intelligence (SQLite remains fine for the single-process operational demo) | Rejected: SQLite + background workers (write contention, no advisory locks) |
| ADR-003 | Queue: **Redis + RQ** recommended (simple, Redis-only, per-job timeouts) unless routing/priorities justify Celery | Rejected for now: in-process threads, DB polling (neither survives restarts) |
| ADR-004 | Sandbox: ephemeral containers launched by a **dedicated runner** (rootless Docker/Podman; optional gVisor) | Rejected: "it runs in the web dyno" — not a sandbox |
| ADR-005 | Extend **LangGraph** with a second graph for code investigations; do not reuse the incident graph | Rejected: one mega-graph (state coupling, approval semantics differ) |
| ADR-006 | Raw scanner output, patches and logs go to **object storage**; DB stores metadata + normalized findings | Rejected: source blobs in PostgreSQL |
| ADR-007 | Findings are normalized into relational rows with a stable fingerprint; re-detection updates occurrences | Rejected: one row per raw scanner hit (duplicate explosion) |
| ADR-008 | AI output is always `confidence` + `evidence` + `hypothesis` flags; never auto-confirmed | Rejected: treating LLM output as a finding source of truth |
| ADR-009 | API stays request/response; long operations return a job id and are polled/streamed | Rejected: blocking scan requests |

---

## 6. Data model plan

Reuse: `organizations`, `users`, `roles`, `user_roles`, `audit_events`.

New groups (UUID PKs, `organization_id` FK + composite indexes, `created_at`/`updated_at`):

### Organization & access
- `teams` (org, name, slug), `team_members` (team, user, team_role)
- `projects` (org, name, key) — grouping for repositories
- `repository_installations` (org, github_installation_id, account_login, account_type, permissions JSON, suspended_at)
- `repository_credentials` — **metadata only** (installation id, key version, rotated_at); ciphertext lives in a secrets manager or encrypted column with an app-level key
- `repository_permissions` (repository, subject_type=user|team, subject_id, permission)
- `repositories` (org, project, installation, github_repo_id, owner, name, default_branch, language, private, is_active, scan_policy JSON)
- `repository_branches` (repository, name, head_sha, is_default)

### Scanning
- `scan_jobs` (repo, branch, commit_sha, trigger=manual|schedule|webhook, status, stage, requested_by, started_at, finished_at, error, dedupe_key UNIQUE)
- `scanner_executions` (scan, scanner_key, version, exit_code, duration_ms, artifact_uri, status)
- `scan_results` (scan, normalized counts by severity/category)
- `scan_artifacts` (scan, kind=sarif|junit|log|patch, uri, bytes, sha256, expires_at)
- `scan_schedules` (repo, cron, branches, policy, next_run_at, enabled)

### Findings
- `code_findings` (repo, fingerprint UNIQUE per repo, rule_id, category, severity, confidence, source=scanner|ai, file_path, line_start, line_end, title, description, suggested_fix, status, first_detected_at, last_detected_at, assigned_to)
- `finding_occurrences` (finding, scan, commit_sha, branch, evidence JSON)
- `finding_status_history` (finding, from, to, actor, reason)
- `finding_comments`, `finding_assignments`

### AI investigation & fixes
- `code_investigations` (finding|repo, status, started_at, completed_at, summary, confidence)
- `code_agent_runs` / `code_agent_steps` (mirror the incident run pattern; separate tables so the two domains never collide)
- `code_patches` (finding, base_commit, status, risk_level, explanation, diff_uri, created_by_agent)
- `patch_files` (patch, path, added_lines, removed_lines, diff_hunk_uri)
- `patch_tests` (patch, framework, command, exit_code, duration_ms)
- `patch_validation_results` (patch, scanner_results JSON, regression_flags, verdict, artifact_uri)

### PRs & approvals
- `pull_requests` (repo, number, url, source_branch, target_branch, head_sha, state, review_state, merged_at)
- `developer_approvals` (patch|pr, actor, decision, comment, decided_at) with UNIQUE (patch, actor) to stop duplicates
- `code_review_comments`

### Security & audit
- `repository_audit_events`, `github_webhook_events` (delivery_id UNIQUE for replay protection, signature_valid, processed_at), `code_execution_audit_events`

Indexes: `(organization_id, status)`, `(repository_id, severity)`, `(repository_id, fingerprint)`, `(scan_id, scanner_key)`, `(pull_requests.repository_id, state)`.

Retention: raw artifacts 30 days (configurable), finding history retained, credentials rotated/revoked on uninstall.

---

## 7. API surface

Mounted at `/api/v1/code-intelligence/` (adapting to existing conventions: `Page[T]`, `AppError` envelope,
`CurrentUser` / `OperatorUser` / `AdminUser`):

| Group | Endpoints | Access |
| --- | --- | --- |
| GitHub | `POST /github/connect`, `GET /github/callback`, `GET /github/installations`, `DELETE /github/installations/{id}`, `GET /github/repositories`, `POST /github/webhooks` (public, signature-verified) | connect/install: admin; webhook: signature |
| Projects | `GET/POST /projects`, `GET/PATCH/DELETE /projects/{id}`, `GET/POST /projects/{id}/repositories` | read: viewer+; write: admin |
| Repositories | `GET/POST /repositories`, `GET/PATCH/DELETE /repositories/{id}`, `POST /repositories/{id}/scan`, `GET /repositories/{id}/health`, `GET /repositories/{id}/findings` | read: viewer+; scan/write: engineer+ (assigned repos) |
| Scans | `GET /scans`, `GET /scans/{id}`, `POST /scans/{id}/cancel`, `GET /scans/{id}/results`, `GET /scans/{id}/logs` | read: viewer+; create/cancel: engineer+ |
| Findings | `GET /findings`, `GET /findings/{id}`, `POST /findings/{id}/investigate`, `POST /findings/{id}/assign`, `GET/POST /findings/{id}/comments`, `PATCH /findings/{id}/status` | read: viewer+; investigate/assign: engineer+ |
| Fixes | `POST /findings/{id}/fix-suggestions`, `GET /patches`, `GET /patches/{id}`, `POST /patches/{id}/validate`, `POST /patches/{id}/approve`, `POST /patches/{id}/reject` | engineer+; approve requires explicit permission |
| PRs | `GET /pull-requests`, `GET /pull-requests/{id}`, `POST /pull-requests/{id}/sync`, `POST /patches/{id}/pull-request` | read: viewer+; create/sync: engineer+ |
| Dashboard | `GET /dashboard/summary`, `GET /dashboard/repository-health` | viewer+ |

Rules: org scoping in every query; 403 for role failures; 404 for cross-tenant objects; pagination on
every list; rate limits on scan/fix/PR creation; audit event for every mutation.

---

## 8. Agent system for code

Nine logical agents, each with a narrow tool allow-list and a Pydantic input/output contract. They run
inside the **worker**, never with shell access; the only way they "touch" code is through tools that read
from the cloned workspace and write patch text.

| Agent | Tools (allow-list) | Output contract | Hard rule |
| --- | --- | --- | --- |
| Repository understanding | tree listing, manifest reader, language detector | stack profile + entry points | read-only |
| Code scanning | scanner result reader, normalizer | normalized findings + evidence | cannot invent findings |
| Bug investigation | file reader (bounded), symbol search, git log | hypothesis list + evidence refs | must separate evidence from assumptions |
| Security analysis | file reader, dependency manifest reader, scanner results | risk explanation + affected files | never downgrades a confirmed scanner finding silently |
| Root cause | finding graph reader, evidence store | ranked causes + contradictions | unverified cause labelled as hypothesis |
| Fix generation | file reader, patch writer | unified diff + explanation + side effects | minimal diff, no refactor-wide rewrites |
| Test & validation | sandbox run (tests/lint/types), result reader | validation report + regressions | cannot claim pass without exit codes |
| Pull request | PR composer, GitHub client | PR body + linked findings | requires recorded human approval |
| Reporting | findings/scan aggregates | health report | no fabricated metrics |

Prompt-injection defence: repository content is wrapped as untrusted data with explicit delimiters;
system policy is never sourced from README/issues/comments; tools reject instruction-like content paths
and never execute commands derived from model output.

---

## 9. Scanning engine

Registry pattern: every scanner is a descriptor + adapter.

```python
@dataclass(frozen=True)
class ScannerSpec:
    key: str                  # "python.ruff"
    languages: tuple[str, ...]
    runtime_image: str        # sandbox image tag
    command: tuple[str, ...]
    timeout_seconds: int
    memory_mb: int
    cpu: float
    output_format: str        # "ruff-json" | "sarif" | "junit" ...
    version_cmd: tuple[str, ...]
```

Adapters parse tool output into a single `NormalizedFinding`:

```
rule_id, category, severity, confidence, file_path, line_start, line_end,
message, evidence_snippet, scanner_key, scanner_version, raw_ref
```

First adapters: Python (Ruff, Pyright, Bandit, pytest, pip-audit), JS/TS (ESLint, tsc, Vitest/Jest,
npm audit), Java (Maven/Gradle test, Checkstyle, SpotBugs, PMD, dependency audit). Language packs are
data, not code paths — adding Go/Rust/C# is a new package, not an API change.

Fingerprint for dedupe: `sha256(repo_id | rule_id | path | normalized_snippet | category)`; line drift
does not create a new finding.

Severity: scanner-native severity mapped through a per-scanner table; AI hypotheses are stored with
`source=ai` and can never raise a scanner finding's severity without human confirmation.

---

## 10. Fix, validation and PR workflow

```
finding.confirmed
  → investigate (agents)
  → patch PROPOSED
  → sandbox apply + tests/lint/types/security
  → VALIDATED | VALIDATION_FAILED
  → AWAITING_APPROVAL
  → approved → PR_CREATED (draft if regressions, only with explicit opt-in)
  → MERGED | REJECTED
```

Guards:
- base commit must still match `patch.base_commit`; otherwise re-validate.
- no writes to the default branch; branch naming `agentops/fix-<finding>-<short-sha>`.
- approvals are single-use, bound to patch version + actor, recorded in `developer_approvals`.
- auto-fix only for allow-listed low-risk classes (formatting, unused imports, simple lint), disabled by
  default and configurable per organization.
- human review mandatory for auth, payments, crypto, migrations, infra, security controls, deletion.

---

## 11. Security model

| Threat | Control |
| --- | --- |
| Malicious repository code | sandbox container, no host mounts, no docker socket, restricted egress, hard timeouts, non-root |
| Token leakage | installation tokens minted server-side, short TTL, never logged/serialized; redaction filter reused |
| Webhook replay/forgery | HMAC signature verification, `X-GitHub-Delivery` uniqueness, timestamp tolerance |
| Prompt injection from repo text | untrusted-data framing, policy isolation, tool allow-lists, no shell from model output |
| Cross-tenant access | `organization_id` filters + `ensure_same_org`, tested with two orgs |
| Dependency compromise | pinned scanner images, checksummed artifacts, pip-audit/npm audit in CI |
| Artifact exfiltration | signed URLs, short retention, per-org prefix |
| SSRF via repo metadata | reuse `core/ssrf.py` for any user-supplied URL |
| Privilege escalation via approvals | backend re-check immediately before action; single-use approvals |

Explicit non-goals: no arbitrary command execution by agents, no production deployment, no automatic
merge, no running untrusted code in the API process.

---

## 12. Frontend plan

New navigation group **Code Intelligence**:

- Repositories (overview + detail)
- GitHub connections
- Scan center
- Scan history
- Findings (list + detail)
- Fix review (diff, validation, approve/reject)
- Pull requests

Required states per page: loading, empty, error, permission-denied, disabled-by-policy, demo-data badge.
All figures come from the API; no fabricated metrics or activity feeds.

Design: dense enterprise tables, monospace for SHAs/paths/finding IDs, severity chips, split diff view.
Keep decorative motion out of these operational screens (see O4).

---

## 13. Deployment and environment

Target topology: Vercel (SPA) · Render API · managed PostgreSQL · managed Redis · dedicated worker host
(container runtime) · S3-compatible bucket.

New environment variables (names only, safe placeholders):

```
GITHUB_APP_ID=
GITHUB_APP_SLUG=
GITHUB_APP_CLIENT_ID=
GITHUB_APP_CLIENT_SECRET=
GITHUB_APP_PRIVATE_KEY_PATH=          # or _B64, never committed
GITHUB_WEBHOOK_SECRET=
REDIS_URL=
SCAN_WORKER_CONCURRENCY=2
SCAN_TIMEOUT_SECONDS=900
SCAN_MEMORY_MB=2048
SCAN_CPU_LIMIT=2
SANDBOX_RUNTIME=docker
ARTIFACT_BUCKET=
ARTIFACT_S3_ENDPOINT=
ARTIFACT_ACCESS_KEY=
ARTIFACT_SECRET_KEY=
OBJECT_STORE_RETENTION_DAYS=30
```

Resource estimate (order-of-magnitude, to be confirmed before purchase): API 1–2 GB RAM; Postgres small
managed instance; Redis 256 MB; worker 4 vCPU / 8 GB for 2–4 concurrent scans; storage tens of GB for
artifacts. No infrastructure will be purchased without explicit approval.

---

## 14. Testing strategy

- Backend unit/integration: auth, RBAC matrix, tenant isolation, webhook signatures, job state machine,
  scanner normalization fixtures, finding lifecycle, patch validation transitions, approval replay.
- GitHub mocked with `respx`/`httpx` stubs; no live credentials in CI.
- Sandbox execution abstracted behind `SandboxRunner`; CI uses a fake runner returning recorded fixtures.
- Migration test: upgrade from empty + downgrade/upgrade of the new revision.
- Frontend: Vitest + Testing Library for findings list/detail, fix review, permission-denied states.
- E2E (Playwright) against a seeded demo org with synthetic repos (labelled DEMO).
- Existing 91 operational tests must stay green; add a regression guard for the incident pipeline.

---

## 15. Phased roadmap

| Phase | Deliverable | Exit criteria | Status |
| --- | --- | --- | --- |
| 1 | Architecture assessment + roadmap (this document) | Reviewed, decisions O1–O4 answered | **DONE** |
| 2 | Code-domain schema, migrations, repositories, RBAC + tenant tests, repository CRUD API | Migration upgrades cleanly; cross-tenant tests pass; 403 matrix tested | **DONE** |
| 3 | GitHub App integration (install flow, install discovery, webhook verification) | Installation + repo discovery verified against a test org; webhook replay rejected | **DONE** — live connection BLOCKED ON O1 |
| 4 | Scanner registry + queue/workers + sandbox runner | One Python repo scans end-to-end with real tool output in a container | **DONE** (registry, queue, worker, demo ingestion); sandbox runner BLOCKED ON O2 |
| 5 | Findings normalization, dedupe, lifecycle, APIs | Re-scan updates occurrences, no duplicates; filters paginate | **DONE** |
| 6 | AI investigation graph + agent run tracking | Evidence-linked findings; hypotheses labelled | **DONE** (deterministic default; live LLM optional) |
| 7 | Patch generation + sandbox validation + approvals | Validated patch with before/after diff and test evidence | **DONE** (static validation; sandbox test execution BLOCKED ON O2) |
| 8 | PR creation + webhook sync | PR created only after recorded approval; status synced | **DONE** — live calls BLOCKED ON O1 |
| 9 | Code Intelligence UI + frontend tests | All pages wired to real APIs with honest states | **DONE** (19 routes; 20 Vitest tests) |
| 10 | Hardening, E2E, deployment docs, readiness report | Full workflow green; security checklist signed | **DONE** (docs + `docs/IMPLEMENTATION_STATUS.md`; Playwright E2E not implemented) |

Dependency order is strict: 2 → 4 → 5 before any AI work; 3 can run in parallel with 2 but needs O1.

---

## 16. Feature classification (per brief §29)

| Feature | Classification |
| --- | --- |
| Operational incidents/alerts/logs/services/investigations/approvals/reports/audit | FULLY IMPLEMENTED AND TESTED |
| Role-based operational workspaces (admin/engineer/viewer) | FULLY IMPLEMENTED AND TESTED |
| GitHub App integration (client, install callback, verified webhooks, discovery, PR creation) | IMPLEMENTED AND TESTED — live connection BLOCKED ON O1 (credentials) |
| Repository management | FULLY IMPLEMENTED AND TESTED |
| Automated scanning engine (registry, queue, worker, demo ingestion, dedupe) | IMPLEMENTED AND TESTED — sandbox-mode execution BLOCKED ON O2 |
| Isolated execution sandbox | RUNNER CLIENT IMPLEMENTED AND CONTRACT-TESTED (`POST /v1/scan`, fail-closed reasons); runner host NOT PROVIDED — operator infrastructure (O2) |
| Findings management (dedupe, lifecycle, comments, triage, assignment) | FULLY IMPLEMENTED AND TESTED |
| Code investigation agents | IMPLEMENTED AND TESTED (deterministic provider default; live LLM optional) |
| AI patch generation/validation | PATCH LIFECYCLE + STATIC VALIDATION IMPLEMENTED AND TESTED; sandbox test execution BLOCKED ON O2 |
| GitHub PR creation/sync | IMPLEMENTED AND TESTED — live calls BLOCKED ON O1 |
| Teams / team-scoped permissions | NOT IMPLEMENTED (schema planned) |
| Object storage | NOT IMPLEMENTED — scanner output is stored on the local artifact volume plus `code_artifacts` (`CODE_ARTIFACT_DIR`, retention purge); no S3-compatible backend |
| Frontend code-intelligence pages | FULLY IMPLEMENTED (19 routes wired to real APIs) |
| Frontend automated tests | IMPLEMENTED (Vitest + Testing Library, 20 tests across 5 files) |
| LangGraph for operational investigations | FULLY IMPLEMENTED AND TESTED (dependency declaration fixed) |

---

## 17. Open decisions (needed from you)

| ID | Decision | Recommendation |
| --- | --- | --- |
| O1 | GitHub App credentials: create a GitHub App for a test org and provide App ID, private key, webhook secret via env (never chat) | Do this before Phase 3; I will provide exact steps and required permissions |
| O2 | Worker/sandbox infrastructure: Redis + a Linux worker host with a container runtime | Required before Phase 4; without it, scans stay disabled rather than unsafe |
| O3 | Database for Code Intelligence: PostgreSQL 16 | Yes; keep SQLite only for the single-process demo/tests |
| O4 | UI direction for Code Intelligence: strict brief §16 (dense, flat) vs the current aurora/3D shell | Strict §16 for code screens; keep the shell for operational screens |
| O5 | Auto-fix policy: which low-risk classes may run without human review | Start with none enabled by default |

---

## 18. Recommended next slice (Phase 2a)

A single, reviewable slice that unlocks everything else without external credentials:

1. `db/models/codeintel/` — organizations-scoped models for repositories, installations (metadata only),
   scan jobs, findings, occurrences.
2. Alembic revision `codeintel_initial` (forward-only on SQLite/PG-compatible types).
3. Repository + service layer with org isolation — shipped as
   `backend/app/repositories/code_intelligence.py` and `backend/app/services/code_repository_service.py` (§19).
4. Endpoints: `GET/POST /code-intelligence/repositories`, detail, `POST /{id}/scan` returning a queued job
   record (execution stays disabled until Phase 4, reported honestly as `PENDING`).
5. RBAC tests: viewer read-only, engineer cannot connect installations, admin-only connect; two-org
   isolation test.
6. Seed: one clearly labelled DEMO repository (no fake findings).

Definition of done: migration applies on a fresh DB and on a copy of the current DB; 100+ tests green;
no operational test changes; OpenAPI docs list the new endpoints.

---

## 19. Implementation addendum (what was actually built)

Phases 2–10 were implemented after this document was written. Deviations from the
original plan, recorded honestly:

- **Queue.** ADR-003 recommended Redis + RQ. The shipped queue is the **database itself**
  (`scan_jobs` with atomic claim, leases, attempt counting and recovery) — no broker to
  operate, correct at the current scale, and covered by tests. Redis remains the right
  upgrade when scan fan-out grows.
- **Endpoint prefix.** §7 planned `/api/v1/code-intelligence/`; the shipped router is
  mounted at **`/api/v1/code/`**, following the existing single-segment convention
  (`/incidents`, `/logs`, ...).
- **Schema.** §6 planned ~30 tables; the shipped revisions (`8bdb180c0db9` then
  `a3f8c1d92e47`) define 20 focused tables. Teams, projects, branch caches and
  credential-metadata tables were deferred rather than scaffolded unused.
- **Environment variables.** §13 listed planned names (`GITHUB_APP_PRIVATE_KEY_PATH`,
  `REDIS_URL`, `ARTIFACT_BUCKET`, ...). The shipped names are those in
  `backend/.env.example`: `GITHUB_APP_PRIVATE_KEY` (PEM text), the `CODE_*` queue and
  artifact settings, the `SANDBOX_*` gate settings and (since the audit remediation)
  `RATE_LIMIT_BACKEND`/`REDIS_URL`, where Redis is the shared limiter, not the queue.
  No object-storage variables exist yet.
- **Investigations.** §8 planned nine agents on a second LangGraph graph. The shipped
  investigation is one provider-abstracted analysis producing summary, root cause,
  confidence and evidence (deterministic by default), persisted in
  `code_investigations`/`code_agent_runs` with the prompt-injection framing intact. A
  separate multi-agent graph remains future work.
- **Frontend.** §12 planned the core page set; 19 routes shipped, including the fixes
  workflow (proposal → validation → approval → PR), code activity/reports and admin-only
  GitHub + settings pages.
- **Audit remediation (CI-6).** The production-readiness audit
  (`docs/FINAL_PRODUCTION_READINESS_AUDIT.md`) found eight issues before real repositories
  could be connected; all eight are fixed with regression tests — dedupe-slot release,
  one-time install-state nonces plus cross-org claim refusal, invitations and org-aware
  login, a Redis limiter backend, an artifact store with retention, secret redaction at
  ingest, worker scan-completion audit events, and batched repository-name lookups. The
  sandbox runner **client** was added at the same time; the runner **host** remains
  operator infrastructure.

Current classified status: `docs/IMPLEMENTATION_STATUS.md`. Setup guides:
`docs/GITHUB_APP_SETUP.md`, `docs/SCANNER_CONFIGURATION.md`, `docs/WORKER_SETUP.md`,
`docs/SANDBOX_SECURITY.md`, `docs/DATABASE_SETUP.md`, `docs/DEPLOYMENT.md`,
`docs/SECURITY.md`.
