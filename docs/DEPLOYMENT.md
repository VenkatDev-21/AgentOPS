# Deployment

AgentOps ships as three moving parts — API, scan worker, frontend — plus PostgreSQL.
Everything is containerized; both the Compose stack and the manual two-terminal path have
been exercised end to end on this machine.

---

## 1. Topology

```
Browser ──▶ nginx (frontend image, serves SPA + proxies /api) ──▶ FastAPI API ──▶ PostgreSQL
                                                                     ▲
                          GitHub webhooks (public URL) ──────────────┘
       scan worker ──▶ PostgreSQL (queue) ; later: ──▶ sandbox runner
```

- The API is stateless (JWT bearer tokens); scale it horizontally behind any proxy.
- The worker holds no inbound surface; scale it with `--scale worker=N` — jobs are
  claimed by lease, so workers never double-execute.
- GitHub's callback and webhook URLs must reach the API over public HTTPS
  (`docs/GITHUB_APP_SETUP.md`).

## 2. Docker Compose

```powershell
Copy-Item .env.example .env     # next to docker-compose.yml; never commit the real file
docker compose up --build       # http://localhost:8080
```

| Service | Image / build | Notes |
| --- | --- | --- |
| `db` | `postgres:16-alpine` | health-checked; volume `agentops-db` |
| `backend` | `./backend` | entrypoint runs `alembic upgrade head`, seeds demo data (skipped when `APP_ENV=production`), then uvicorn; image healthcheck on `/health`; artifact volume mounted |
| `worker` | `./backend` | same image, entrypoint overridden to `python -m app.worker.scan_worker --interval 2`; waits for the backend's healthcheck so migrations exist first; its own health check inspects PID 1 (`/proc/1/cmdline`) because it serves no HTTP — the image's `/health` probe could never pass here |
| `frontend` | `./frontend` | nginx serving the built SPA, `/api` proxied to the backend |

Both backend and worker share the `x-backend-environment` anchor in
`docker-compose.yml`, so configuration (including all `CODE_*`, `SANDBOX_*`,
`GITHUB_*`, `RATE_LIMIT_BACKEND`/`REDIS_URL` and artifact-retention variables) is defined
once and passed through from the root `.env`.

The `code-artifacts` volume is mounted at `/app/storage/code-intelligence` in both
containers. The image pre-creates that directory owned by the non-root `app` user, so a
freshly created volume is writable by the worker. A volume created by an image older
than this change is `root`-owned, and the worker then logs `artifact_store_failed` while
scans still succeed with no stored files; repair it once with
`docker compose exec -u root worker chown -R app:app /app/storage/code-intelligence`.

Two scaling notes: the scan queue is the database, so extra workers need nothing else;
but rate-limit counters are per process unless `RATE_LIMIT_BACKEND=redis` with a
reachable `REDIS_URL` (add a `redis` service or use a managed instance — otherwise each
API replica limits independently).

Honesty note: this compose stack has been built and run locally with all four containers
healthy (see `docs/IMPLEMENTATION_STATUS.md`); a fresh host or deployment still needs its
own smoke test. The manual quick start below remains a verified fallback path, and its
entrypoints are the same commands used by the containers.

## 3. Manual deployment path (verified)

```powershell
# backend
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env
alembic upgrade head
python -m app.seed
uvicorn app.main:app --host 0.0.0.0 --port 8000     # terminal 1

# worker (terminal 2)
.\.venv\Scripts\python.exe -m app.worker.scan_worker --interval 2

# frontend (terminal 3)
cd ..\frontend
npm install
npm run build
npm run preview     # or serve dist/ behind your own proxy
```

## 4. Production checklist

| Item | Requirement |
| --- | --- |
| `APP_ENV` | `production` |
| `DEBUG` | `false` |
| `SECRET_KEY` | ≥ 32 chars, generated (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `DATABASE_URL` | `postgresql+psycopg://...` — SQLite is refused in production |
| `CORS_ORIGINS` | JSON array of the real browser origin(s), e.g. `["https://app.example.com"]` — a bare URL or comma separated list aborts startup |
| `FRONTEND_ORIGIN` | single URL, no JSON, e.g. `https://app.example.com` |
| `CODE_DEMO_SCANS_ENABLED` | `false` — demo fixtures are a development/demo tool |
| `SANDBOX_EXECUTION_ENABLED` | keep `false` until a compliant runner exists (`docs/SANDBOX_SECURITY.md`) |
| `GITHUB_*` | set per `docs/GITHUB_APP_SETUP.md` before exposing the GitHub page |
| TLS | terminate at your proxy/load balancer; the API honors `X-Forwarded-*` (`--proxy-headers`) |
| `ALLOW_PUBLIC_REGISTRATION` | leave `false` — an unattended signup joins the default organization as an engineer; invitations cover real onboarding |
| Demo seed | skipped automatically when `APP_ENV=production` |

For a managed platform (Render for the API and PostgreSQL, Vercel for the
static frontend), follow the same checklist through `render.yaml`,
`frontend/vercel.json` and `docs/RENDER_DEPLOYMENT.md`: the differences are
that the database URL arrives as `postgresql://...` (the app rewrites it to the
psycopg 3 driver), that migrations run in the container entrypoint because free
services have no shell and no `preDeployCommand`, and that the browser calls
the API cross-origin, so `CORS_ORIGINS` must hold the exact Vercel origin.

### 4.1 Creating the first administrator

The demo seed is the only code path that creates an account with a published
password, and production refuses it. Provisioning is also disabled by default,
so a fresh production deployment has no users and no way to invite one. Bootstrap
it once, in this order:

1. Start with development settings (`APP_ENV=development`) so the idempotent seed
   creates the three demo accounts in the default organization.
2. Sign in as `admin@agentops.dev`, change that password immediately
   (`POST /api/v1/auth/change-password`), then deactivate the `engineer@` and
   `viewer@` demo accounts under **People & roles** — their passwords are public.
3. Switch to production settings: `APP_ENV=production`, `DEBUG=false`, a fresh
   `SECRET_KEY` of at least 32 characters, and the PostgreSQL `DATABASE_URL`.
   Restart. The seed and `init_db()` are both skipped from then on and
   `alembic upgrade head` owns the schema.
4. Onboard everyone else with **People & roles → Invite**, which mints an
   address-bound invitation. Keep `ALLOW_PUBLIC_REGISTRATION` unset.

Where there is no shell to run steps 1-3 (Render and similar platforms), set
`BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` instead: the startup hook
`bootstrap_first_admin` creates exactly one administrator when the database holds
no users, then becomes a no-op. Remove both variables and redeploy afterwards.
See `docs/RENDER_DEPLOYMENT.md` section 7.

## 5. Health and observability

- `GET /health` — liveness (used by the container healthcheck).
- `GET /api/v1/health/ready` — database + LLM readiness; `503` when degraded.
- Logs are structured JSON with request IDs; every error response carries the same
  request id, so a browser report maps to one server log line.
- The audit trail (admin-only UI + `GET /api/v1/audit`) records who did what, including
  GitHub connections, approvals and PR requests.

## 6. Upgrades

1. Back up the database.
2. Deploy the new backend image/venv.
3. `alembic upgrade head` runs in the container entrypoint (or manually for the venv path).
4. Restart workers after the API so both sides read the same settings.
