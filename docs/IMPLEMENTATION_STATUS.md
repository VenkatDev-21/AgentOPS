# Implementation status report

> **HISTORICAL SNAPSHOT (2026-12-15).** Written before the cleanup that removed the legacy
> operational incident product, the `viewer` role, payment-reliability checks, GuardKnight
> demo content and standalone reporting. Counts, route lists and feature claims below refer
> to that snapshot; the legacy operational product is no longer part of the application.
> See `README.md` for the current product surface.

**Date:** 2026-12-15 (refreshed) · **Scope:** full AgentOps platform (operational product + Code
Intelligence extension + production-readiness remediation) · **Method:** every claim
below was verified by running the named command on this machine. Nothing is reported as
done because a file exists. See `docs/FINAL_PROJECT_AUDIT.md` and `docs/TEST_RESULTS.md`
for the 2026-12-15 verification run (277 passed, 1 skipped) and webhook-hardening changes.

---

## 1. Verification — exact commands and results

| # | Command (cwd) | Result |
| --- | --- | --- |
| 1 | `./.venv/Scripts/python.exe -m pytest -p no:cacheprovider` (backend; `-q` is already in `addopts`) | **277 passed, 1 skipped** (in-memory SQLite; the skip is the opt-in live OpenAI smoke test; 29 offline tests are the Gemini contract suite) |
| 2 | `.\.venv\Scripts\python.exe -m ruff check app tests` (backend) | **All checks passed!** (line length 110) |
| 3 | `npm run build` (frontend) | **success** — `tsc -b` clean under `strict` + `noUnusedLocals`; vite emitted `dist/` |
| 4 | `npm test` (frontend) | **5 files passed, 20 tests passed** (Vitest + Testing Library, jsdom) |
| 5 | `alembic upgrade head` (fresh database via `DATABASE_URL`) | **applied** `8b16878b9c53 -> 76e7281e8895 -> 8bdb180c0db9 -> a3f8c1d92e47` |
| 6 | `docker compose config --quiet` + `docker compose ps` (repo root) | **exit 0** — services `db,backend,frontend,worker`; `ps` reported all four containers `healthy`; volumes `agentops-db` and `code-artifacts` preserved; `backend`+`worker` image rebuilt with the OpenAI SDK and restarted without touching volumes |

## 2. Implemented and verified

### 2.1 Operational product (pre-existing, preserved)

Incidents with an enforced state machine, alerts, logs (upload → parse → redact →
search), services + dependency graph + blast radius + SSRF-guarded health checks,
dashboard analytics, the seven-agent LangGraph investigation with approval gate and
checkpoints, simulated remediation, reports (MD/PDF/CSV), knowledge base + hybrid RAG,
user administration, append-only audit + LLM usage ledger. All covered by the suite; no
operational test was weakened by any of the Code Intelligence work.

### 2.2 Code Intelligence backend

| Area | Delivered |
| --- | --- |
| Schema | 20 tables across revisions `8bdb180c0db9` and `a3f8c1d92e47`: repositories, scan queue/executions, findings + occurrences + events + comments, investigations, agent runs, patches/validations/approvals, PR records, GitHub installations/install states/webhook events, organization invites, code artifacts — all org-scoped with query-pattern indexes |
| Repositories | registration (admin), detail, disconnect, per-repository and org-wide listing; language-aware defaults; manifest detection from real file listings (`scanners/detect.py`) |
| Scan queue | dedupe keys that are released when a job reaches a terminal state, atomic claim, leases (`CODE_SCAN_LEASE_SECONDS`), attempt caps, recovery of expired leases, cancel, `blocked` as a real terminal state, integrity-race containment |
| Worker | `python -m app.worker.scan_worker [--once|--interval N|--worker-id X]`; demo-fixture executor and a gated remote sandbox executor; artifact writing with retention purge; structured logs; scan-completion audit events |
| Sandbox runner client | `SandboxExecutor` dispatches `POST /v1/scan` over HTTP to an isolated runner with bearer auth and documented limits; every pre-flight and transport failure raises `SandboxUnavailable` and the job is recorded `blocked` with an explicit reason (`sandbox_disabled`, `sandbox_not_configured`, `runner_token_missing`, `repository_not_clonable`, `no_scanners_for_language`, `runner_unreachable`, `runner_error` for non-2xx, `runner_response_invalid`) |
| Scanner registry | 14 declarative scanner specs (Python/JS-TS/Java) with commands, config files, output formats, network flags; public catalog endpoint |
| Findings engine | normalization for ruff/pyright/bandit/pytest-style output, fingerprint dedupe, occurrence history, reopen-on-regression, timeline events, comments, triage/bulk update/assignment, rich filters, secret masking before persistence |
| Investigations | provider-abstracted analysis (summary, root cause, confidence, evidence); deterministic provider default with honest `ai_generated` labelling |
| Patches | proposals with unified diffs, static validation persisted verbatim, one recorded decision per approver, explicit "tests were not executed" acknowledgement, superseding |
| Pull requests | creation only for approved patches with asserted `head_branch_ready`; blocked reasons (`github_not_configured`, `fix_branch_not_pushed`) recorded, never silent |
| GitHub App | RS256 App JWT → installation tokens; one-time-use signed install state (`github_install_states`) binding a callback to one organization and user, with cross-organization claim refusal; live API verification before storage; discovery + sync; HMAC-verified webhooks with delivery idempotency |
| Multi-organization | organization provisioning endpoint, single-use invitations (`organization_invites`) that fix the joining organization and role, org-aware login (`organization` slug) with an explicit ambiguity error instead of a silent wrong-org login |
| Security | RBAC matrix enforced server-side, tenant isolation with 404-on-cross-tenant, dual-key login rate limiting (per IP+account and per IP) with a pluggable memory/Redis backend, audit events on every code mutation |

### 2.3 Production-readiness remediation (audit findings F1–F8)

| Finding | Fix | Regression test |
| --- | --- | --- |
| F1 re-scan inside the dedupe bucket → 500 | terminal jobs release their dedupe slot; a lost insert race is resolved as a dedupe hit or retried | `tests/test_scan_queue_dedupe.py` |
| F2 installation attachment not ownership-verified | one-time signed state nonce (org + user + jti) stored server-side and consumed once, plus refusal to attach an installation another organization already claims | `tests/test_github_install_state.py` |
| F3 login resolved only the default organization | invite tokens + org provisioning + org-aware login with explicit ambiguity | `tests/test_multi_org.py` |
| F4 rate limiting in-process only | `RATE_LIMIT_BACKEND=redis` ZSET backend (lazy import, fails open with a warning), dual-key login windows | `tests/test_rate_limiting.py` |
| F5 `CODE_ARTIFACT_DIR` configured but unused | artifact store writes raw scanner output, indexes it in `code_artifacts`, exposes list/download endpoints and purges by retention | `tests/test_artifacts.py` |
| F6 secrets stored verbatim in snippets | findings redacted (`[REDACTED:<kind>]`) before persistence and again on read, counts logged instead of values; token/secret/key compounds and provider token prefixes are covered (an `API_TOKEN` value was initially missed) | `tests/test_finding_redaction.py` |
| F7 audit stream lacked scan completion | shared `record_repo_event` helper; the worker records `scan.succeeded/failed/blocked` without a `User` | `tests/test_audit_coverage.py` |
| F8 per-page O(all repositories) name maps | paginated name lookups for scan lists | `tests/test_performance_pagination.py` |

Additional remediation work with its own coverage: sandbox runner contract
(`tests/test_sandbox_runner.py`), language/manifest detection
(`tests/test_scanner_detection.py`), artifacts (`tests/test_artifacts.py`).

### 2.4 Code Intelligence frontend (React + TypeScript)

Every operational and Code Intelligence route wired to real APIs through the typed
client: code overview + health, repositories list/detail, scan center + history + scan
detail (live polling, blocked-reason banners), findings explorer + detail (occurrences,
timeline, comments, triage, assignment, investigations, patch proposal modal with diff
preview), investigations + fix proposals, patch detail (diffs, validation history,
approvals, decision modal, PR card), validation queue, approvals queue, pull requests,
code activity, portfolio report, admin-only GitHub App page and code settings. Every page
states capability truth (CapabilityStrip), badges demo data, and shows blocked reasons
instead of hiding them. No decorative buttons, no fabricated statistics.

**Gaps:** organizations and invitations are API-only (no admin screen yet), and stored
scan artifacts are downloadable through `/code/scans/{id}/artifacts` +
`/code/artifacts/{id}` but are not yet linked from the scan detail screen.

### 2.5 Documentation and configuration

- `docs/` guides: **GITHUB_APP_SETUP**, **SCANNER_CONFIGURATION**, **WORKER_SETUP**,
  **SANDBOX_SECURITY**, **DATABASE_SETUP**, **DEPLOYMENT**, **RENDER_DEPLOYMENT**,
  **SECURITY**, plus the architecture contract with an implementation addendum.
- `README.md`: quick start, phase table (through CI-6), API surface, screens, test
  counts, docs index, honest limitations.
- `backend/.env.example` and root `.env.example` carry the complete Code Intelligence
  section plus `RATE_LIMIT_BACKEND`/`REDIS_URL` and the artifact retention knobs;
  variable names match `Settings` exactly (no env prefix).
- `docker-compose.yml` shares one environment anchor between API and worker (38 keys),
  passes the new rate-limit and artifact variables through, mounts the artifact volume
  on both, and runs a `worker` service that waits for the backend healthcheck and then
  monitors its own process (`/proc/1/cmdline`) instead of the image's HTTP probe, which
  it can never answer. LLM credentials are split into a separate `x-llm-environment`
  anchor attached **only** to the API container; the worker never calls a model, so
  `OPENAI_API_KEY` and `LLM_API_KEY` are not injected into it. Gemini reuses the
  existing `LLM_API_KEY`/`LLM_MODEL` settings (no duplicate variables), and compose
  defaults `LLM_MODEL` to the free-tier-eligible `gemini-3.8-flash`.

## 3. Blocked (with the exact unblock)

| Capability | State | Unblock |
| --- | --- | --- |
| Live GitHub connection | App client, callback, signed install state, webhooks, discovery, PR creation are code-complete and unit-tested; **no real App exists** | Operator creates the GitHub App and sets `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_APP_SLUG` — then connects an installation via `/code/github` (`docs/GITHUB_APP_SETUP.md`) |
| Real scan execution | The runner **client** is implemented and contract-tested against `httpx.MockTransport`; no runner host exists, so sandbox jobs are refused with `sandbox_not_configured` | Operator provisions an isolated host implementing `POST /v1/scan` per `docs/SANDBOX_SECURITY.md`, then sets `SANDBOX_EXECUTION_ENABLED=true`, `SANDBOX_RUNNER_URL`, `SANDBOX_RUNNER_TOKEN` |
| Sandbox-based patch validation | Static validation only | Same runner as above; without it the approval UI enforces the "tests were not executed" acknowledgement instead of pretending |
| Redis rate limiter | Backend implemented and unit-tested via an injected backend; **never exercised against a real Redis server here** | Point `REDIS_URL` at a reachable Redis and set `RATE_LIMIT_BACKEND=redis`; add a Redis service to compose or use a managed instance |
| Docker deployment | Compose YAML is valid; images **built and running**: `db`, `backend`, `frontend`, `worker` all `healthy`, and a live mock-provider investigation was re-run over nginx :8080 | Repeat the E2E against containers after any image change (`docker compose up -d --build backend worker`) |
| OpenAI provider | Official SDK + Responses API integrated behind `app/llm/`, 25 offline tests, redaction and config guards; **no real OpenAI API call has been made** — `OPENAI_API_KEY` is empty and the live smoke test (`RUN_OPENAI_LIVE_TEST=1`) is skipped by design | Set `LLM_PROVIDER=openai` + `OPENAI_API_KEY` (and optionally `OPENAI_MODEL`) in `.env`, restart backend, then run `python -m pytest tests/test_openai_live_smoke.py -v` with `RUN_OPENAI_LIVE_TEST=1` |
| Gemini provider (free tier) | REST `generateContent` provider behind `app/llm/`, 29 offline tests (`tests/test_gemini_provider.py`): header-based key (`x-goog-api-key`, never the URL), thinking-part filtering, configuration-vs-transient error taxonomy, 429/5xx retries, timeout/network failure, malformed body/output, blocked prompts, usage ledger (free-tier model recorded at 0.00), Google key redaction (both `AIza…` and `AQ.…` express-key shapes), health/readiness and the production boot guard. **Live-verified 2026-12-12 with a synthetic incident**: four agents (`intake` → `remediation_planner`) completed 4/4 steps on `gemini-3.8-flash`, 3,486 prompt + 1,055 completion tokens, zero retries, `llm_degraded=false`, cost 0.00 in `llm_usage`. One real defect was found and fixed: the edge proxy's 120s `/api/` timeout returned 504 for runs the backend finished, now 900s with a regression test (`tests/test_proxy_config.py`) | Already enabled in `.env` (`LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.8-flash`). Free-tier prompts and outputs may be used to improve Google's products — use synthetic/demo incidents only, never real customer data, logs, credentials or PII |
| E2E (Playwright) | Not implemented | Recommended next hardening step; API + component layers are covered |

Per the governing directive, none of these were faked: no fabricated credentials, no
simulated scan results, no fake PR URLs, no decorative capability claims.

## 4. Deliberate non-goals (unchanged)

No repository code execution on the API host or worker; no auto-merge, auto-deploy or
model-driven infrastructure changes; no personal access tokens; no operational-feature
regressions.

## 5. Suggested next steps

1. Create the GitHub App (`docs/GITHUB_APP_SETUP.md`) and connect one test repository —
   this unblocks discovery, webhooks and the PR path end to end.
2. Provision a runner host against the `POST /v1/scan` contract in
   `docs/SANDBOX_SECURITY.md` §4 and flip the sandbox switches.
3. Build and run the compose stack once, then repeat the audit E2E against it.
4. Add an admin UI for organizations/invitations (the API is ready).
5. Add Playwright E2E over the seeded demo organization once 1–3 are in place.
