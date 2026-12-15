# Test Results — AgentOPS Intelligence

**Date:** 2026-12-15  
**Environment:** Windows local workspace + read-only production probes against Render and Vercel.

## 1. Backend tests

Command (from `backend/`):

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
```

Result:

```text
277 passed, 1 skipped, 418 warnings in 71.05s (0:01:11)
```

Notes:
- The skipped test is the opt-in live OpenAI smoke test; all offline tests ran.
- Warnings are third-party deprecation warnings from `langsmith`/`langgraph` and test coverage; no failures.
- Before the webhook hardening changes, the same suite reported `276 passed, 1 skipped`; after adding the new regression test it reports `277 passed, 1 skipped`.
- Targeted webhook verification run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_code_intelligence.py -p no:cacheprovider -k webhook
```

Result:

```text
2 passed, 12 deselected
```

## 2. Backend lint

Command (from `backend/`):

```powershell
.\.venv\Scripts\python.exe -m ruff check app tests
```

Result:

```text
All checks passed!
```

## 3. Frontend tests

Command (from `frontend/`):

```powershell
npm test
```

Result:

```text
Test Files  5 passed (5)
Tests       20 passed (20)
```

Test files:
- `src/test/api.test.ts` (4)
- `src/test/codeComponents.test.tsx` (7)
- `src/test/codeScanDetail.test.tsx` (4)
- `src/test/incidentActionsRBAC.test.tsx` (2)
- `src/test/primaryNavigation.test.tsx` (3)

Warnings were limited to React Router v7 future-flag notices and Node localStorage experimental notices; no failures.

## 4. Frontend production build

Command (from `frontend/`):

```powershell
npm run build
```

Result:

```text
tsc -b && vite build
✓ built in 27.28s
```

Emitted production `dist/` assets; TypeScript strict build passed.

## 5. Database migrations

Command (fresh temporary SQLite database via `DATABASE_URL`, then removed):

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
```

Result:

```text
alembic_exit=0
a3f8c1d92e47 (head)
```

Migration chain applies cleanly from an empty database. Temporary verification database was deleted after the check.

## 6. Docker Compose validation

Command (from repository root):

```powershell
docker compose config --quiet
docker compose ps --format '{{.Service}} {{.State}} {{.Health}}'
```

Result:
- `docker compose config --quiet`: **exit 0**
- `docker compose ps`: **NOT VERIFIED** — Docker Desktop Linux engine pipe was unavailable:

```text
failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine
```

No containers were started/stopped/recreated during this audit.

## 7. Secret scan and diff hygiene

Commands (from repository root):

```powershell
.\backend\.venv\Scripts\python.exe .audit\scan_committable_secrets.py
git diff --check
```

Result:

```text
scanned 464 files, skipped 25013 (ignored or binary)
12 synthetic test credential(s) ignored (tests and their JUnit output)
0 potential secret(s)
```

`git diff --check`: clean (no whitespace errors).

## 8. Dependency and security tooling

| Tool | Result |
| --- | --- |
| `python -m pip check` | `No broken requirements found.` |
| `python -m bandit -r app -q` | **NOT AVAILABLE** — `No module named bandit` |
| `python -m pip_audit --version` | **NOT AVAILABLE** — `No module named pip_audit` |
| `npm audit --json` | **8 advisories**: 2 critical, 2 high, 4 moderate |
| `npm audit --omit=dev --json` | Production set includes `react-router`/`react-router-dom` advisories |

### npm audit details

| Package | Severity | Direct? | Suggested fix | Notes |
| --- | --- | --- | --- | --- |
| `react-router` | high | no | `react-router-dom@7.18.7` (major) | Multiple advisories including open redirect and ReDoS; range `6.0.0 - 7.18.2` |
| `react-router-dom` | moderate | yes | `react-router-dom@7.18.7` (major) | Direct dependency currently `^6.26.2` |
| `vite` | high | yes | `vite@8.4.3` (major) | Dev/build dependency |
| `vitest` | critical | yes | `vitest@5.1.2` (major) | Dev/test dependency |
| `@vitest/mocker`, `esbuild`, `tinypool`, `vite-node` | moderate/critical | no | via Vitest/Vite major upgrades | Transitive dev tooling |
| `react-router` (full audit) | high | no | major upgrade | See above |

**Decision:** No blind major upgrades were applied because `react-router-dom` 6→7 and Vite/Vitest major bumps require compatibility verification. Track as manual/remediation action with full frontend test/build gates.

## 9. Production read-only checks

| Check | Result |
| --- | --- |
| `GET https://agentops-intelligence-api.onrender.com/health` | HTTP 200 |
| `GET https://agentops-intelligence-api.onrender.com/api/v1/health` | HTTP 200 |
| `GET https://agentops-intelligence-api.onrender.com/api/v1/health/ready` | HTTP 200; database `ok` (8.49 ms), LLM `ok`, production |
| `GET https://agentops-intelligence-api.onrender.com/api/v1/code/github/status` (unauthenticated) | HTTP 401 (expected) |
| `GET https://agentops-intelligence.vercel.app/` | HTTP 200 |
| `POST /api/v1/auth/login` with supplied production admin credentials | **HTTP 401 `Invalid email or password`** |
| Render runtime logs around webhook delivery | **NOT VERIFIED** — no Render CLI/API credentials or dashboard access in session |
| `webhook_events` row for latest signed delivery | **NOT VERIFIED** — no production database access |
| Actual signed GitHub webhook delivery | **NOT VERIFIED** — delivery result screenshot/log/DB row not available; no new delivery triggered |

## 10. Tests not executed / not possible in this session

- Browser-driven E2E on the production frontend (only HTTP availability checked).
- Live LLM generation through Gemini or OpenAI (contract/offline tests only; skipped opt-in OpenAI test).
- Real sandbox scan execution (runner does not exist; jobs intentionally blocked).
- Real GitHub PR creation/branch push (requires approved patch and GitHub configuration; not triggered).
- Docker container runtime/health (daemon unavailable).
- Render log inspection and production SQL queries (access unavailable).
- Bandit / pip-audit (not installed).

## 11. Webhook regression test added

`backend/tests/test_code_intelligence.py::test_webhook_verifies_signature_before_parsing_and_acknowledges_ping` verifies:

1. Malformed JSON with an invalid `X-Hub-Signature-256` returns **HTTP 401**, proving signature verification happens before JSON parsing.
2. A correctly HMAC-SHA256-signed app-level `ping` payload returns **HTTP 200** with `status=processed`, `event=ping`, and the matching delivery ID.
3. The persisted `webhook_events` row has `event="ping"`, `status="processed"`, and `error=None`.
