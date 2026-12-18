# Deploying AgentOPS Intelligence on Render + Vercel

This is a **submission/demo deployment guide** for a split architecture: **Vercel
hosts the frontend, Render hosts the backend and PostgreSQL.** Render's free
services are **not** production-grade hosting: they sleep, they have no shell,
their disk is ephemeral, and the free database is deleted after 30 days. Vercel's
free Hobby plan is intended for non-commercial personal projects. Section 11
lists every limitation and Section 12 describes what a durable deployment needs.

Everything in this repository is prepared for the Blueprint in
[`render.yaml`](../render.yaml). The repository is published to GitHub
(`https://github.com/VenkatDev-21/AgentOPS`, branch `main`) and the Vercel
production frontend (`agentops-intelligence`) is live at
`https://agentops-intelligence.vercel.app`. The Render backend deployment is
still being verified as of the final launch check — run Section 9 once its
health endpoints stop returning 404.

---

## 1. Architecture

```
browser
  │  HTTPS
  ├──────────────► <project>.vercel.app                       Vercel (static, free)
  │                 frontend/ → npm run build → dist/
  │                 SPA rewrite + CSP + HSTS from frontend/vercel.json
  │                        │
  │                        │  fetch https://…onrender.com/api/v1/…
  │                        ▼  CORS pre-flight + bearer token
  └──────────────► agentops-intelligence-api.onrender.com      Render Web Service (Docker, free)
                    (backend/Dockerfile, Uvicorn on $PORT)
                        │  private network (postgresql://…)
                        └──► agentops-db                        Render Postgres (free)
```

| Local Compose service | Where it runs now | Why |
| --- | --- | --- |
| `db` (postgres) | Render Postgres, `plan: free` | Same engine and migrations; no Docker volume exists on Render |
| `backend` (uvicorn) | Web Service from the existing `backend/Dockerfile` | The image already migrates and reads `PORT` |
| `frontend` (nginx) | **Vercel** static project rooted at `frontend/` | nginx only served files and proxied `/api`; Vercel serves the files and the browser calls the API directly |
| `worker` (scan queue) | **not deployed** | Render has no free worker plan, and no critical workflow needs it |

**Why the worker is omitted.** Incident intake, investigation, root-cause
analysis, remediation planning, approvals, verification and reporting all run
synchronously inside the API request (a live four-agent Gemini run takes about
2.5 minutes). The worker only drains the optional Code Intelligence scan queue
(`app/worker/scan_worker.py` claims `ScanJob` rows). Without it, requesting a
repository scan leaves the job `queued`; nothing else degrades. Do not add a
`type: worker` block to the Blueprint — a free worker definition cannot run.

The frontend and the API are on **different origins** now (Vercel vs
`onrender.com`), so the API's CORS allow-list must hold the exact Vercel
production origin. It is a prompted Blueprint value (`sync: false`), not a
literal in `render.yaml`: see Section 2.3 and 8.

---

## 2. Creating the Blueprint

Render can only deploy from a Git remote. The repository is already published at
`https://github.com/VenkatDev-21/AgentOPS` on branch `main`, which is the remote
Render should connect to.

### 2.1 Repository state

No `git init` or first push is needed. `.gitignore` excludes `.env`, `*.db`,
`storage/`, `node_modules/`, `dist/`, and the whole `.audit/` directory, so local
audit evidence, generated reports and any local token-bearing files stay out of
Git. Keep it that way.

### 2.2 Create the Blueprint

1. Render Dashboard → **New → Blueprint**.
2. Connect the repository. Render reads `render.yaml` from the root.
3. Review the two resources (`agentops-intelligence-api`, `agentops-db`) and the
   five prompted values (`LLM_API_KEY`, `BOOTSTRAP_ADMIN_EMAIL`,
   `BOOTSTRAP_ADMIN_PASSWORD`, `FRONTEND_ORIGIN`, `CORS_ORIGINS`).
4. Enter the prompted values (Sections 4 and 5), then **Apply**.

Dashboard-only configuration that a Blueprint cannot express: custom domains
(none needed for the demo), and the two "delete me" actions after the first
successful boot (removing `BOOTSTRAP_ADMIN_*`, Section 7).

### 2.3 Service names are load-bearing

A Blueprint **cannot interpolate** one service's URL into another service's
environment variables, and it cannot know the Vercel origin at all. The Vercel
project already exists (`agentops-intelligence`, live at
`https://agentops-intelligence.vercel.app`), so four values have to be stated
(or verified) by hand:

| Where | Value | How it is set |
| --- | --- | --- |
| Vercel env `VITE_API_BASE_URL` | `https://agentops-intelligence-api.onrender.com/api/v1` | Vercel project (already configured) |
| `frontend/vercel.json` CSP `connect-src` | `https://agentops-intelligence-api.onrender.com` | committed file |
| Render `FRONTEND_ORIGIN` | `https://agentops-intelligence.vercel.app` | prompted at Blueprint creation |
| Render `CORS_ORIGINS` | `["https://agentops-intelligence.vercel.app"]` | prompted at Blueprint creation |

Use the exact production domain — no trailing slash, no wildcard. If the Vercel
production domain changes, correct `FRONTEND_ORIGIN` and `CORS_ORIGINS` in the
Render dashboard (Environment → edit → save; the service redeploys) and update
`VITE_API_BASE_URL` only if the API hostname changed.

If the Render **API** name is taken instead, Render appends a suffix. Rename the
service in `render.yaml`, then update `VITE_API_BASE_URL` in Vercel and the CSP
`connect-src` in `frontend/vercel.json` to the new hostname. A stale hostname
fails closed (the browser blocks the call); it never silently points elsewhere.

### 2.4 Deployment order

Vercel is already deployed and points at the Render API, so the remaining order
is:

1. **Apply the Render Blueprint** (database + API) with
   `FRONTEND_ORIGIN=https://agentops-intelligence.vercel.app` and
   `CORS_ORIGINS=["https://agentops-intelligence.vercel.app"]`. Wait for
   `/api/v1/health/ready` to report ready.
2. **Reconcile.** Confirm the Vercel production domain matches the origin typed
   into Render. If it differs, update `FRONTEND_ORIGIN` and `CORS_ORIGINS` in
   Render (the CSP `connect-src` only names the API, so it does not change).
3. **Verify** with Section 9 before showing it to anyone.

---

## 3. Service configuration

### Backend — `agentops-intelligence-api`

| Setting | Value |
| --- | --- |
| Type / runtime | Web Service / Docker |
| Root directory | `backend` |
| Dockerfile | `./Dockerfile` (existing, unchanged apart from the port probe) |
| Health check path | `/api/v1/health/ready` |
| Start command | `backend/docker-entrypoint.sh` (image `ENTRYPOINT`) |

The container's entrypoint is the whole startup contract:

1. `alembic upgrade head` — the schema is owned by Alembic.
2. Demo seed skipped because `APP_ENV=production`.
3. `uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers`.

`preDeployCommand` is **paid-plan only**, and free services have no shell or
one-off jobs, so running migrations from the entrypoint is the only option that
works on the free plan. Uvicorn honours Render's injected `PORT` (default
`10000`); Compose leaves it unset and keeps `8000`.

The health check is suitable for deployment: `GET /api/v1/health/ready` is
unauthenticated and returns `503` when the database probe fails, so Render stops
routing to an instance that cannot serve requests. `GET /health` remains the
liveness endpoint used by the Docker `HEALTHCHECK`.

### Frontend — Vercel project (there is no Render static service)

| Setting | Value |
| --- | --- |
| Provider / preset | Vercel, framework preset **Vite** |
| Root directory | `frontend` (the repository root is one level above) |
| Install command | leave the default: Vercel detects `package-lock.json` and runs `npm install` |
| Build command | `npm run build` (`tsc -b && vite build`) |
| Output directory | `dist` |
| Config file | `frontend/vercel.json` (build, rewrite and headers, versioned with the code) |
| Environment variable | `VITE_API_BASE_URL` = `https://agentops-intelligence-api.onrender.com/api/v1` (Production) |
| SPA fallback | rewrite `/:path((?!assets/).*)` → `/index.html` |

`vercel.json` carries the whole frontend configuration, so the dashboard stays at
its defaults. The rewrite excludes `/assets/`, so content-hashed bundles are
never shadowed by `index.html`: `/incidents/<id>` survives a refresh while
`/assets/index-*.js` is still served as a file. Vercel applies the `headers`
block to every response, replacing what `frontend/nginx.conf` does in the local
Compose stack — same CSP, HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options`
and `Referrer-Policy`.

Only `VITE_API_BASE_URL` belongs in Vercel. Never add `LLM_API_KEY`,
`SECRET_KEY`, `DATABASE_URL` or any other backend secret: every `VITE_*` value is
**inlined into the public JavaScript bundle**. `VITE_PROXY_TARGET` and
`VITE_DEMO_ACCOUNTS` are developer conveniences and are not set at all.

---

## 4. Environment variable names

Values live in the Render dashboard, never in Git. Names only:

**Backend**

| Variable | Purpose | Source in Blueprint |
| --- | --- | --- |
| `APP_ENV` | `production` gates every hardening check | literal |
| `DEBUG` | must be `false` in production | literal |
| `SECRET_KEY` | signs JWTs and GitHub install state | `generateValue` |
| `DATABASE_URL` | PostgreSQL DSN | `fromDatabase: agentops-db / connectionString` |
| `FRONTEND_ORIGIN` | Vercel production origin; also builds the GitHub App install redirect | `sync: false` (prompted) |
| `CORS_ORIGINS` | JSON array holding exactly that origin | `sync: false` (prompted) |
| `LLM_PROVIDER` | `gemini` (or `mock` for a keyless demo) | literal |
| `LLM_API_KEY` | Google AI Studio key | `sync: false` |
| `LLM_MODEL` | free-tier Gemini model | literal |
| `ALLOW_PUBLIC_REGISTRATION` | `false` | literal |
| `BOOTSTRAP_ADMIN_EMAIL` | one-time first admin | `sync: false` |
| `BOOTSTRAP_ADMIN_PASSWORD` | one-time first admin | `sync: false` |
| `RATE_LIMIT_BACKEND` | `memory` (single instance) | literal |
| `CODE_ARTIFACT_DIR` | empty: ephemeral disk, no artifact store | literal |

Optional, only when you change the deployment: `LLM_TIMEOUT_SECONDS`,
`ACCESS_TOKEN_EXPIRE_MINUTES`, `HEALTH_CHECK_ALLOWLIST`, `CLIENT_IP_HOP`
(Section 9.5), `REDIS_URL` + `RATE_LIMIT_BACKEND=redis` (Section 11).

**Frontend (set in Vercel, not Render)**

| Variable | Purpose |
| --- | --- |
| `VITE_API_BASE_URL` | absolute API base **including `/api/v1`**, inlined at build time into the public bundle |

Scope it to Production. A Preview deployment gets a different origin, which the
API's CORS allow-list does not contain; do not widen CORS to make previews work.
Do not set `VITE_PROXY_TARGET` (dev server only) or `VITE_DEMO_ACCOUNTS`
(publishes demo credentials into the public bundle).

---

## 5. Secret setup

| Secret | How it is provided | Notes |
| --- | --- | --- |
| `SECRET_KEY` | Render generates a 256-bit base64 value | Rotating it invalidates every issued token |
| `DATABASE_URL` | reference, never copied | Render injects `postgresql://…`; `app/core/config.py` rewrites the scheme to the installed `psycopg` 3 driver |
| `LLM_API_KEY` | typed into the dashboard (`sync: false`) | Backend-only; never returned by an endpoint or logged |
| `BOOTSTRAP_ADMIN_EMAIL` / `_PASSWORD` | typed into the dashboard (`sync: false`) | Delete after the first boot |

Vercel holds **no secrets**: its only variable is the public `VITE_API_BASE_URL`.
The Gemini key, JWT secret and database credentials exist only in Render.

Rules that still apply: never commit `.env`; treat any value that appears in a
log, screenshot or report as compromised; use a Gemini key created for this
demo, and keep the deployment on synthetic incidents only (the Gemini free tier
may use prompts and outputs to improve Google's products).

If you do not have a Gemini key, set `LLM_PROVIDER=mock`. The app then runs
deterministically with no network calls; the production startup check only
demands a key when a live provider is selected.

---

## 6. Database

* **Engine:** Render Postgres, `plan: free` (1 GB, shared). Same PostgreSQL
  engine as Compose, so `alembic upgrade head` behaves identically.
* **Connection:** the Blueprint injects `fromDatabase.connectionString`, which
  is the **private-network** URL. No public exposure is required.
* **Driver:** Render hands out `postgresql://…`. SQLAlchemy would map that to
  psycopg2, which this image does not install, so `Settings` rewrites the scheme
  to `postgresql+psycopg://…`. Credentials, host, port, database name and query
  options are untouched. An explicit `+driver` is never overridden.
* **Migrations:** `alembic upgrade head` runs in the container entrypoint on
  every boot. It is idempotent; the first deploy creates the schema, later ones
  apply new revisions. Alembic reads `DATABASE_URL` through the same settings
  object, so no second URL needs configuring.
* **No development seed:** `APP_ENV=production` makes `app/seed/demo.py` refuse
  and the entrypoint skips it. The three demo accounts (`admin@agentops.dev`
  and friends) do **not** exist on Render.
* **No data transfer:** Docker volumes and `backend/agentops.db` stay on your
  machine. The Render database starts empty.
* **Expiry:** the free Postgres instance **expires 30 days after creation**,
  enters a 14-day grace period, and is then deleted with its data. There are no
  backups and no point-in-time recovery on the free plan. Export before day 30:

  ```powershell
  # Copy the external connection string from the database's Connect panel.
  pg_dump --no-owner --format=custom "$env:RENDER_EXTERNAL_DATABASE_URL" > agentops-demo.dump
  ```

  Keep the dump out of Git (`*.dump` is not committed).
* **Pooling:** not available on free. The single API instance uses a small
  SQLAlchemy pool, which is fine at this scale.

---

## 7. First-admin bootstrap

Production refuses the demo seed, public registration is disabled, and
invitations require an existing administrator — and Render gives no shell for
the documented seed-rotate-invite sequence. `BOOTSTRAP_ADMIN_EMAIL` and
`BOOTSTRAP_ADMIN_PASSWORD` close that gap:

1. During Blueprint creation, enter the administrator's e-mail and a password
   that satisfies the API policy (≥ 10 characters, at least one letter and one
   digit, not a common password).
2. On the first boot, `bootstrap_first_admin` runs immediately after the
   organization/roles bootstrap. It acts only when **both** values are set
   **and** the `users` table is empty. It creates one account with the `admin`
   role in the default organization and writes an `auth.admin_bootstrapped`
   audit event.
3. Sign in, then **delete both variables in the dashboard and redeploy**. Until
   you do, every restart re-evaluates the hook — it is a no-op once any user
   exists, but the password should not stay in the configuration.

Safety properties: it never creates a second account, never resets a password,
never promotes an existing user, and never logs or audits the password. A weak
password aborts startup with a message naming the rule (not the value) rather
than leaving you with an unadministrable deployment.

Onboard everyone else through **People & roles → Invite**
(`ALLOW_PUBLIC_REGISTRATION` stays `false`).

---

## 8. Domains and HTTPS

* **Frontend:** the Vercel production domain (`agentops-intelligence.vercel.app`, or a custom
  domain you attach). Vercel terminates TLS and serves HTTPS by default.
* **Backend:** the assigned `onrender.com` hostname. Render terminates TLS at its
  edge and redirects HTTP to HTTPS. The app performs no HTTP→HTTPS redirect of
  its own (behind a proxy it cannot see the original scheme reliably).
* **HSTS** is sent by both hosts with `max-age=31536000`: `frontend/vercel.json`
  sets it on Vercel's responses, and `RequestContextMiddleware` sets it on API
  responses when `APP_ENV=production`. Neither uses `includeSubDomains`, because
  the parent domain is not yours.
* **CORS** is an explicit allow-list holding exactly the Vercel production
  origin. There is no wildcard and `allow_credentials=True` stays safe.
  Preview deployments (`<project>-<hash>-<team>.vercel.app`) are a *different*
  origin and are **not** allowed. If a preview must reach the API, add that one
  exact origin to `CORS_ORIGINS` deliberately, test, then remove it.
* **Tokens** are sent in the `Authorization` header (bearer), not in cookies, so
  cookie `Secure`/`SameSite` flags do not apply. The known limitation — tokens in
  `localStorage` — is inherited from the SPA and recorded in the launch-readiness
  report.

---

## 9. Verification after the first deploy

### 9.1 Health

```powershell
curl.exe -i https://agentops-intelligence-api.onrender.com/health
curl.exe -i https://agentops-intelligence-api.onrender.com/api/v1/health
curl.exe -i https://agentops-intelligence-api.onrender.com/api/v1/health/ready
```

Expected: `200` and `{"status":"ok", …}` from all three. The two liveness probes
(`/health` and `/api/v1/health`) only confirm the API process is up;
`/api/v1/health/ready` proves the database and LLM components are usable and
returns `503` when the database probe fails — see Section 10. A first request
after inactivity may take ~1 minute (cold start); Render's health check waits
for the instance to boot.

### 9.2 Frontend (Vercel)

```powershell
curl.exe -I https://agentops-intelligence.vercel.app/
curl.exe -I https://agentops-intelligence.vercel.app/incidents
```

Both return `200` (`/incidents` is the SPA rewrite → `index.html`). The response
carries the CSP, HSTS, `X-Frame-Options: DENY` and `X-Content-Type-Options`.

### 9.3 The browser can reach the API cross-origin

The SPA and the API are different origins, so the pre-flight is the check that
matters most:

```powershell
curl.exe -i -X OPTIONS https://agentops-intelligence-api.onrender.com/api/v1/auth/login `
  -H "Origin: https://agentops-intelligence.vercel.app" `
  -H "Access-Control-Request-Method: POST" `
  -H "Access-Control-Request-Headers: content-type"
```

Expect `200` with `access-control-allow-origin:
https://agentops-intelligence.vercel.app`. A missing or different header means
`CORS_ORIGINS` does not match the Vercel domain: fix it in the Render dashboard
and let the service redeploy — never add `*` or a domain suffix wildcard.

Then in the browser: sign in and confirm in DevTools → Network that
`/api/v1/auth/login` goes to `…onrender.com` with no CORS error and status `200`.
The first call after idle can take ~1 minute (cold start).

### 9.4 The bundle points at Render, not localhost

```powershell
Select-String -Path frontend\dist\assets\*.js -Pattern "onrender.com","localhost"
```

`onrender.com` must appear; `localhost` must not. The same check is part of the
validation run recorded in `.audit/VERCEL_RENDER_ALIGNMENT_REPORT.md`.

### 9.5 Client address behind Render's proxy

The rate limiter and the audit trail resolve the caller from the **last**
`X-Forwarded-For` hop — the one Render's edge appends — so a client-supplied
prefix cannot rotate the limiter identity. `uvicorn` also runs with
`--proxy-headers --forwarded-allow-ips="*"`, which is acceptable only because the
container port is reachable exclusively through Render's proxy.

If audit rows show Render's edge address instead of the browser's, set
`CLIENT_IP_HOP=first` (for an edge that overwrites the header) and restart. A
`forwarded_for_unparsable` warning in the logs means a hop was not an IP
literal; the limiter falls back to the transport peer rather than keying on
attacker-controlled text.

### 9.6 Workers and scans

`Code Intelligence → scan jobs` will remain `queued`. That is expected without a
worker; see Section 11.

---

## 10. Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Deploy fails: `SECRET_KEY must be set to a strong value` | `SECRET_KEY` missing/short | Keep `generateValue: true`; do not paste a value into `render.yaml` |
| Deploy fails: `DEBUG must be false in production` | `DEBUG` overridden | Set `DEBUG=false` |
| Deploy fails: `SQLite is not supported in production` | `DATABASE_URL` missing or a literal sqlite URL | Use the `fromDatabase` reference |
| Deploy fails: `LLM_PROVIDER=gemini requires LLM_API_KEY` | Key not entered | Enter the key, or switch `LLM_PROVIDER=mock` |
| Deploy fails: `BOOTSTRAP_ADMIN_PASSWORD does not meet the password policy` | Weak bootstrap password | Use ≥ 10 chars with a letter and a digit, then redeploy |
| `OperationalError: … psycopg2 …` | A URL bypassed `Settings` | Never hardcode the DSN; always go through `DATABASE_URL` |
| Instance restarts in a loop; `/health/ready` 503 | Database unreachable or expired | Check the database's status; an expired free instance must be recreated (Section 11) |
| Login works but every screen reports a network/CORS error | `CORS_ORIGINS` does not match the Vercel origin, or the API hostname was renamed | Correct `FRONTEND_ORIGIN` and `CORS_ORIGINS` in the dashboard (Section 2.3), then re-run the pre-flight in 9.3 |
| Browser blocks the app with a CSP `connect-src` error | API origin missing (or stale) in the CSP | Update `connect-src` in `frontend/vercel.json`, commit and redeploy Vercel |
| Browser blocks the app with a mixed-content error | the bundle was built with an `http://` API URL | Set `VITE_API_BASE_URL` to the `https://` origin and redeploy — Vite inlines it at build time, so changing it requires a new build |
| Refresh on a nested route 404s | SPA rewrite missing | Keep the rewrite in `frontend/vercel.json` (Section 3) |
| Requests fail with `429` from one office | Per-IP login window | Wait for the window, or raise `AUTH_RATE_LIMIT_PER_MINUTE` deliberately |
| Cold start ~1 minute after idle | Free instance spun down | Expected on the free plan; upgrade for always-on |
| Scan jobs stay `queued` | No worker deployed | Expected; run the worker on a paid plan if scans are needed |

Logs are structured JSON; each browser error carries a `request_id` that appears
on the matching server log line. The audit trail (`Admin → Audit`) records
logins, bootstrap, invitations and approvals.

---

## 11. Free-plan limitations

| Area | Free Render | Impact on this deployment |
| --- | --- | --- |
| Web service compute | Sleeps after ~15 min without traffic, ~1 min cold start | First visitor after idle waits; keep the demo warm before presenting |
| Instances | 1 (no horizontal scaling) | `RATE_LIMIT_BACKEND=memory` is accurate; Redis is required if you ever run more than one |
| Disk | Ephemeral | Uploads, `CODE_ARTIFACT_DIR` and anything written to disk vanish on deploy/restart; the artifact store is disabled |
| Shell / jobs | No shell, no one-off jobs | Migrations must run in the entrypoint; there is no `docker exec` |
| `preDeployCommand` | Paid plans only | Not used |
| Private network, inbound | Not available | The API cannot be called from another Render service privately; the frontend uses the public HTTPS origin |
| Postgres | 1 GB, **expires 30 days after creation**, 14-day grace, then deleted; no backups; no pooling | Export with `pg_dump` before expiry; treat all demo data as disposable |
| Workers | No free background worker | Worker not deployed; scan jobs stay queued |
| Frontend host (Vercel Hobby) | Free, 100 GB bandwidth/month, 100 deployments/day | Personal, non-commercial use only; no team seats. A commercial submission needs a paid Vercel plan |
| Bandwidth/builds | 100 GB/month, 500 build minutes (workspace-wide) | Fine for a demo |
| Instance hours | 750 free hours/month per workspace | The Blueprint provisions one Render web service, so a single always-on API stays inside the pool (~720 h); sleep behaviour keeps a demo well under it |

Explicitly out of scope on the free plan: durable storage, high availability,
backups, TLS certificates you control, log retention beyond the dashboard's
window, and any SLA.

---

## 12. Upgrade path for durable production use

| Requirement | Change |
| --- | --- |
| Frontend durability | Vercel Pro for commercial use, plus a custom domain whose DNS you control |
| Always-on API | Web Service `plan: starter` (or higher) |
| Schema changes without downtime | Add `preDeployCommand: alembic upgrade head` (now allowed) and keep the entrypoint migration for safety |
| Shared rate limiting | Render Key Value (Redis) + `RATE_LIMIT_BACKEND=redis`, `REDIS_URL` from the Key Value instance |
| Code Intelligence scans | Add `type: worker`, `runtime: docker`, same root directory, `startCommand: python -m app.worker.scan_worker --interval 2` (paid) |
| Durable artifacts | A persistent disk or object storage, then set `CODE_ARTIFACT_DIR` |
| Database durability | Paid Postgres plan (backups, PITR) and a tested restore procedure |
| Sandboxed scans | Provision the runner described in `docs/SANDBOX_SECURITY.md`; until then sandbox scans stay `blocked` |
| Secrets lifecycle | Rotate `SECRET_KEY` (invalidates tokens), the Gemini key and the GitHub App credentials on a schedule |
| Edge hardening | Add `TrustedHostMiddleware` once Render's health-check `Host` header is verified, plus a WAF/CDN if the API becomes public |
| Token storage | Move the SPA off `localStorage` to short-lived, HttpOnly cookies with CSRF protection |

---

## Appendix — local validation

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests

cd ..\frontend
npm test
npm run build

cd ..
docker compose config --quiet
backend\.venv\Scripts\python.exe .audit\validate_render_blueprint.py
backend\.venv\Scripts\python.exe .audit\validate_vercel_config.py
```

The Blueprint validator checks field names against Render's published schema
and verifies the repository facts a schema cannot see (paths, build output,
hostnames, CORS, secret handling). The Vercel validator checks
`frontend/vercel.json` against the Vercel configuration docs and against this
repository. See `.audit/VERCEL_RENDER_ALIGNMENT_REPORT.md` for the recorded
results.
