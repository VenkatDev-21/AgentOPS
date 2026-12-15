# Manual Actions Required — AgentOPS Intelligence

**Date:** 2026-12-15  
**Use:** Operator checklist to close verification gaps. Items are ordered by impact.

---

## Priority 1 — Required before claiming production readiness

### 1. Fix/confirm production administrator login
- **Observed:** `POST /api/v1/auth/login` with the supplied production admin credentials returned **HTTP 401 `Invalid email or password`** (one attempt in this session, plus initial one).
- **Action:** Confirm the correct production email/password, or reset the administrator password through an authorized Render/Postgres procedure. Do not repeatedly retry to avoid rate-limit/lockout.
- **Then verify:** `GET /api/v1/auth/me`, dashboard summary, admin-only `GET /api/v1/code/github/status`, installations, repositories.
- **Security:** Rotate/replace any temporary admin password and remove `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` from Render once the intended account exists.

### 2. Capture actual signed GitHub webhook evidence
- **Observed:** The latest signed ping redelivery result screenshot, Render log line, and `webhook_events` row were not available in the verification environment. Actual signed delivery remains **NOT VERIFIED** independently.
- **Preconditions:**
  - Deploy the local webhook hardening commit (signature-before-parse, ping processed) after review.
  - Warm Render by calling `GET /api/v1/health/ready` and waiting for HTTP 200.
- **Action:**
  1. In GitHub App → Advanced → Recent Deliveries, open the existing ping redelivery or trigger one safe ping redelivery.
  2. Capture HTTP status and response body; expected HTTP 200, `event: "ping"`, `status: "processed"` on the deployed hardening.
  3. In Render logs, capture the `POST /api/v1/code/github/webhook` line around the delivery timestamp.
  4. In Render Postgres, read-only query:
     ```sql
     SELECT delivery_id, event, action, status, received_at, processed_at, error
     FROM webhook_events
     WHERE delivery_id = '<delivery-id>';
     ```
     Expected: `event='ping'`, `status='processed'`, `processed_at` set, `error IS NULL`.
- **Do not:** expose secrets, disable signature verification, or send repeated deliveries.

### 3. Add missing GitHub App event subscriptions
- **Reported current subscriptions:** `installation_target`, `pull_request`, `push`.
- **Backend supported:** `installation`, `installation_repositories`, `push`, `pull_request`.
- **Action:** In GitHub App settings, subscribe to:
  - `installation`
  - `installation_repositories`
  - `push` (already present)
  - `pull_request` (already present)
- `installation_target` is recorded and ignored by current backend code; do not rely on it for installation state changes.
- Do not delete/recreate installation `193141957`.

### 4. Review and deploy the local webhook hardening
- **Local changes:** signature verification before JSON parsing; ping explicitly `processed`; regression tests; docs table-name correction; new audit docs.
- **Verified locally:** 277 backend tests passed, 1 skipped; ruff clean; secret scan 0 findings.
- **Action:** Review diff, commit only intended files (leave unrelated staged `README.md` and `docs/RENDER_DEPLOYMENT.md` untouched unless intentionally included), push to `main`, confirm Render Live, verify health.
- **Do not:** force-push or deploy unverified changes.

---

## Priority 2 — Production reliability/functionality

### 5. Address Render Free cold starts
- Render free service sleeps after ~15 minutes idle; cold start ~50–60 seconds; GitHub webhook clients time out sooner.
- **Action:** For reliable webhook reception, upgrade to an always-on Render instance or use a keep-alive monitor. For testing, always warm `/api/v1/health/ready` first and send one safe delivery.

### 6. Provision a background scan worker for production
- `render.yaml` has no worker service; local `app.worker.scan_worker` exists and is tested.
- **Action:** Add a Render worker/background service using the backend image/entrypoint with the same DB/code env, excluding LLM keys if not needed. Alternatively run a scheduled worker process.
- **Verify:** queued scan transitions from `queued` to terminal state; no production worker means scans stay queued.

### 7. Provision an isolated sandbox runner (or keep feature disabled)
- **Current:** `sandbox_execution_enabled=false`; no runner exists; jobs record `blocked` with explicit reasons.
- **Action:** Provision a runner meeting `docs/SANDBOX_SECURITY.md`: isolated per job, non-root, no Docker socket, no host filesystem mounts, no inherited app secrets, network disabled by default, CPU/memory/process/time limits, cleanup, authenticated communication.
- **Do not:** enable sandbox execution by env var alone.

### 8. Configure persistent artifact storage (if required)
- `CODE_ARTIFACT_DIR` is empty in `render.yaml`; artifact capability unavailable in production.
- **Action:** Attach persistent Render disk/volume and set `CODE_ARTIFACT_DIR` only if artifact download/retention is needed.

### 9. Configure Redis-backed rate limiting (if scaling)
- Production currently uses `RATE_LIMIT_BACKEND=memory`; counters are per process.
- **Action:** Provision Redis and set `RATE_LIMIT_BACKEND=redis` + `REDIS_URL` if using multiple API instances/workers.

### 10. Verify production Gemini live behavior (optional evidence)
- Readiness reports LLM configured/ok; offline contract tests pass. Live generation was not re-run this session.
- **Action:** Run one controlled synthetic investigation against production after admin login works; do not use sensitive data.

---

## Priority 3 — Security/quality follow-ups

### 11. Evaluate frontend dependency upgrades
`npm audit` reports 8 advisories:
- `react-router-dom` / `react-router` (high/moderate; **production dependency**; fix requires major upgrade to `react-router-dom@7.18.7`).
- `vite` (high), `vitest` (critical), `esbuild`, `@vitest/mocker`, `tinypool`, `vite-node` (dev tooling transitive; fixes require major upgrades).
- **Action:** Plan a separate upgrade branch; run `npm test`, `npm run build`, and browser E2E after upgrade. Do not blindly apply major upgrades to production.

### 12. Install and run missing security tooling in CI/local
- `bandit` and `pip-audit` are not installed in the local virtualenv.
- Docker Desktop daemon was unavailable for container runtime verification; `docker compose config --quiet` passed.
- **Action:** Install/run Bandit and pip-audit; start Docker Desktop and verify `docker compose up` health for `db`, `backend`, `worker`, `frontend`.

### 13. Optional frontend/API gaps
- Organizations/invitations admin UI is not implemented (API-only).
- Stored scan artifacts are downloadable via API but not linked from scan detail UI.
- No admin API/UI lists `webhook_events`; verification currently needs DB query. Add an admin-only read endpoint if needed.
- Duplicate webhook delivery handling overwrites prior status with `duplicate`; consider preserving original outcome/note and containing concurrent unique-ID races.

### 14. Verify production browser E2E
- Production frontend returned HTTP 200 but browser click-through was not executed this session.
- **Action:** After valid admin login, verify Login → Dashboard → Code pages → GitHub page → Logout (note: logout revokes all sessions for that user; use a dedicated test account or expect session revocation).

---

## Completion evidence checklist

- [ ] Production admin login succeeds (`200`) with a rotated/confirmed password.
- [ ] `GET /api/v1/code/github/status` returns `configured=true` and no missing settings.
- [ ] Installation `193141957` listed active; repository discovery/sync verified.
- [ ] GitHub App has `installation` and `installation_repositories` subscriptions in addition to `push`/`pull_request`.
- [ ] Local webhook hardening commit pushed and Render reports Live.
- [ ] Render warmed; signed ping delivery shows HTTP 200, `event=ping`, and response status `processed`.
- [ ] Render log line shows webhook request completed without timeout.
- [ ] `webhook_events` row verified by delivery ID.
- [ ] Render worker provisioned (if queued scans are expected to execute).
- [ ] Sandbox runner provisioned and validated, or kept explicitly disabled.
- [ ] Dependency advisories triaged/upgraded with regression tests.
- [ ] Temporary admin password rotated; bootstrap admin env vars removed.
