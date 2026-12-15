# Deployment Guide — AgentOPS Intelligence

**Date:** 2026-12-15  
**Production frontend:** `https://agentops-intelligence.vercel.app/`  
**Production backend:** `https://agentops-intelligence-api.onrender.com/`  
**Production health:** `https://agentops-intelligence-api.onrender.com/api/v1/health/ready`  
**Deployment branch:** `main`

> This guide lists environment variable **names** only. Never commit `.env` files, private keys, tokens, or passwords.

---

## 1. Current deployment state

- Backend production base commit verified earlier: `0284f57b8f236a23ef4c0939b167cec5372dc08f`.
- Local working tree contains additional webhook hardening (signature verification before JSON parsing; ping acknowledged as `processed`) that is **not yet deployed**.
- Render backend service: Docker web service `agentops-intelligence-api`, `plan: free`, health check path `/api/v1/health/ready`.
- Render Postgres database: `agentops-db`.
- Vercel frontend: static React/Vite deployment.
- Production health checks currently return HTTP 200:
  - `/health`
  - `/api/v1/health`
  - `/api/v1/health/ready` (database `ok`, LLM `ok`)
- Production frontend root returns HTTP 200.
- Production admin login with supplied credentials returned `401 Invalid email or password`; authenticate/reset before assuming dashboard access works.

---

## 2. Render architecture and entrypoint

Backend container (`backend/Dockerfile`, driven by `render.yaml`):

1. Runs `alembic upgrade head`.
2. Skips demo seeding when `APP_ENV=production`.
3. Starts `uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips="*"`.

Production environment requirements (names only):

- Core: `APP_ENV=production`, `DEBUG=false`, `SECRET_KEY` (>= 32 chars), `DATABASE_URL`, `FRONTEND_ORIGIN`, `CORS_ORIGINS` (JSON array in env), `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`.
- Bootstrap (one-time): `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` — remove once the first admin exists.
- GitHub App: `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_APP_SLUG`, `GITHUB_WEBHOOK_SECRET`.
- Rate limiting: `RATE_LIMIT_BACKEND`, optional `REDIS_URL`.
- Optional artifacts: `CODE_ARTIFACT_DIR`, `CODE_ARTIFACT_RETENTION_DAYS`, `CODE_ARTIFACT_MAX_BYTES`.
- Sandbox (keep disabled until runner exists): `SANDBOX_EXECUTION_ENABLED=false`, plus runner variables only when provisioned.

**Render Free service behavior:** free instances sleep after roughly 15 minutes of inactivity and can take roughly 50–60 seconds to cold-start. GitHub webhook delivery timeouts are shorter. For reliable webhook delivery, warm the service before testing or use an always-on Render plan/keep-alive monitor.

---

## 3. Safe deployment procedure for the local webhook hardening

The current local changes have passed:

- Backend full suite: 277 passed, 1 skipped.
- Ruff: clean.
- Frontend tests: 20 passed.
- Frontend build: clean.
- Secret scan: 0 potential secrets.

Steps:

1. Review the diff and ensure only intended files are staged/committed. Do **not** include unrelated staged changes (`README.md`, `docs/RENDER_DEPLOYMENT.md`) unless intentionally wanted.
2. Commit with a conventional message. Example:
   ```text
   fix: verify GitHub webhook signatures before parsing
   ```
3. Push to `origin/main` without force-pushing.
4. Confirm Render auto-deploys the new commit and report is **Live**.
5. Wait for `/api/v1/health/ready` to return HTTP 200.
6. Before webhook testing, call `GET /api/v1/health/ready` to warm the instance.
7. Perform **one** safe GitHub App `ping` redelivery; capture GitHub HTTP status/body, Render log line, and `webhook_events` row.
8. Confirm response body contains `event: "ping"` and HTTP 200; expected status is `processed` on the new code.

Do not change Render environment variables or GitHub App settings as part of a code deploy unless separately authorized. Do not trigger repeated deliveries.

---

## 4. Production verification checklist

| Check | Endpoint / action | Expected |
| --- | --- | --- |
| Liveness | `GET /health` | HTTP 200 |
| API liveness | `GET /api/v1/health` | HTTP 200 |
| Readiness | `GET /api/v1/health/ready` | HTTP 200; database ok; LLM ok |
| Frontend | `GET https://agentops-intelligence.vercel.app/` | HTTP 200 |
| Unauthenticated admin route | `GET /api/v1/code/github/status` | HTTP 401 |
| Admin login | `POST /api/v1/auth/login` with valid production credentials | HTTP 200 and user/org payload |
| GitHub status | `GET /api/v1/code/github/status` with admin bearer token | `configured=true`, no missing settings |
| Installations | `GET /api/v1/code/github/installations` | Installation `193141957` active |
| Repositories | `GET /api/v1/code/repositories` | Expected repository listed |
| Webhook ping | GitHub Recent Deliveries → safe ping redelivery | HTTP 200; `event=ping`; DB row in `webhook_events` |
| Render logs | Dashboard logs around delivery timestamp | No timeout/error; request completed |

---

## 5. Local development and Docker

Backend local:

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend local:

```powershell
cd frontend
npm run dev
```

Worker (local/demo scans):

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.worker.scan_worker --once
```

Docker Compose:

```powershell
docker compose config --quiet
docker compose up -d
docker compose ps
```

Note: Docker Desktop daemon was not reachable during this audit, so container runtime was not re-verified; `docker compose config --quiet` passed and compose healthcheck tests pass in pytest.

---

## 6. GitHub App manual setup requirements

Webhook URL:

```text
https://agentops-intelligence-api.onrender.com/api/v1/code/github/webhook
```

Required subscriptions:

- `installation` (backend handles created/deleted/suspend/unsuspend state changes)
- `installation_repositories` (backend handles added/removed repository changes)
- `push` (queues sandbox scan only when runner exists)
- `pull_request` (tracks known PR records)

Previously observed App subscriptions contained `installation_target`, `pull_request`, and `push`. `installation_target` is not handled by backend code; add the missing `installation` and `installation_repositories` subscriptions. Do not delete/recreate the installation.

---

## 7. Known production blockers

- Production admin login currently fails with `401` using supplied credentials.
- No Render worker service is defined in `render.yaml`; queued scans need a worker.
- No isolated sandbox runner exists; keep sandbox execution disabled.
- `CODE_ARTIFACT_DIR` is empty in `render.yaml`; artifact downloads are unavailable until persistent storage is configured.
- Render logs and production DB require operator access for webhook evidence verification.
- `npm audit` reports 8 dependency advisories requiring controlled upgrades (not applied in this audit).
