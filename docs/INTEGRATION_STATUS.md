# Integration Status — AgentOPS Intelligence

**Date:** 2026-12-15  
**Rule:** Only variable **names** are listed; no secrets, tokens, keys, passwords, or environment values appear in this document.

Status values: **Configured / Not configured / Invalid / Unverified / Blocked**.

| Integration | Status | Required environment variable names | External dashboard action required | Safe next steps |
| --- | --- | --- | --- | --- |
| **PostgreSQL (production database)** | **Configured and verified** | `DATABASE_URL` | None for basic connectivity; Render Postgres dashboard access needed for direct row inspection | Production readiness reports database `ok` (~8.49 ms). Use a read-only SQL session to verify `webhook_events` delivery rows. |
| **Gemini LLM provider** | **Configured; contract tests pass; live generation not re-run this session** | `LLM_PROVIDER=gemini`, `LLM_API_KEY`, `LLM_MODEL` | None unless rotating API key | Production readiness reports LLM `ok` (provider `gemini`, model `gemini-3.8-flash`). Run one controlled synthetic investigation if live generation evidence is required. |
| **GitHub App authentication** | **Configured / earlier verified** | `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_APP_SLUG`, `GITHUB_WEBHOOK_SECRET` (optional: `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`) | GitHub App settings: confirm installation `193141957` remains active and repository access is correct | Private key parsing now validates RSA PEM and reports missing/invalid settings. Re-check `GET /api/v1/code/github/status` after resolving production admin login. |
| **GitHub App webhooks** | **Implemented and locally tested; actual signed delivery NOT VERIFIED in this session** | `GITHUB_WEBHOOK_SECRET` | GitHub App → General → Webhook URL `https://agentops-intelligence-api.onrender.com/api/v1/code/github/webhook`; subscribe to `installation`, `installation_repositories`, `push`, `pull_request` | Current App subscriptions were previously observed as `installation_target`, `pull_request`, `push`; add missing `installation` and `installation_repositories`. Warm Render before a single safe ping; inspect HTTP 200 body, Render log, and `webhook_events` row. Deploy local hardening first. |
| **GitHub repository discovery/sync** | **Earlier verified; current session NOT VERIFIED** | GitHub App variables above | None beyond App permissions (`Contents: Read and write`, metadata read) | Confirm via authenticated admin endpoint / GitHub page after login is fixed. Do not trigger unnecessary production syncs. |
| **Background scan worker** | **Local: implemented and tested. Production Render: Not configured / Blocked** | Worker uses the same backend env (`DATABASE_URL`, `SECRET_KEY`, scan/code settings); no LLM key required | Render dashboard/service blueprint change to add a worker process | `render.yaml` defines API, database, and frontend config but no worker service. Add a Render worker/service or run a scheduled/separate worker before expecting queued scans to process. |
| **Sandbox runner (real repository execution)** | **Not configured / Blocked** | `SANDBOX_EXECUTION_ENABLED`, `SANDBOX_RUNNER_URL`, `SANDBOX_RUNNER_TOKEN`, `SANDBOX_IMAGE`, `SANDBOX_TIMEOUT_SECONDS`, `SANDBOX_MEMORY_MB`, `SANDBOX_CPU_LIMIT`, `SANDBOX_NETWORK_DISABLED` | Provision an isolated runner service matching `docs/SANDBOX_SECURITY.md`; verify non-root, no Docker socket, no host mounts, no inherited secrets, network disabled, CPU/memory/process/time limits, cleanup, authenticated HTTPS | Keep `SANDBOX_EXECUTION_ENABLED=false` until the runner exists and passes security verification. Demo fixture scans are explicitly synthetic and never execute repository code. |
| **Scan artifact storage** | **Local: implemented. Production: Not configured / Blocked** | `CODE_ARTIFACT_DIR`, `CODE_ARTIFACT_RETENTION_DAYS`, `CODE_ARTIFACT_MAX_BYTES` | Attach a persistent Render disk/volume if artifact download is required | `CODE_ARTIFACT_DIR` is empty in `render.yaml`; artifact capability is reported unavailable. Configure a persistent directory only after confirming storage/retention needs. |
| **Redis-backed rate limiting** | **Not configured / Unverified** | `RATE_LIMIT_BACKEND`, `REDIS_URL` | Provision Redis (e.g., Render Key Value/managed Redis) if multi-instance rate limiting is required | Single-instance production uses `RATE_LIMIT_BACKEND=memory`; in-process counters are not shared across instances/workers. Configure Redis only when scaling beyond one API process. |
| **OpenAI provider (optional)** | **Not configured** | `OPENAI_API_KEY` (optional: `OPENAI_MODEL`, `OPENAI_BASE_URL`, `OPENAI_TIMEOUT_SECONDS`) | None unless choosing OpenAI instead of Gemini | Leave unset unless explicitly switching `LLM_PROVIDER=openai`; live OpenAI smoke test is opt-in and skipped by default. |
| **Email notifications** | **Not implemented / Not configured** | None defined in settings | None | No SMTP/email integration exists in the repository; do not advertise email alerts. |
| **SIEM/Splunk connector** | **Not implemented / Not configured** | None defined in settings | None | Logs and alert ingestion endpoints exist, but no Splunk/SIEM forwarding connector is implemented. |
| **External security scanners (real execution)** | **Catalog and normalization implemented; execution Blocked** | Sandbox runner variables above; scanner commands are defined in `app/scanners/registry.py` | Provision sandbox runner with scanners installed | Scanner registry lists 14 declarative specs; actual command execution requires the isolated sandbox runner. Demo fixture ingestion replays recorded output and is labeled synthetic. |

## Production capability snapshot (read-only checks)

- `GET /health` → **HTTP 200**
- `GET /api/v1/health` → **HTTP 200**
- `GET /api/v1/health/ready` → **HTTP 200**, database `ok`, LLM `ok`, production environment
- `GET /api/v1/code/github/status` unauthenticated → **HTTP 401** (expected)
- `POST /api/v1/auth/login` with supplied production admin credentials → **HTTP 401 `Invalid email or password`** (authenticated integration status not re-queried)
- `GET https://agentops-intelligence.vercel.app/` → **HTTP 200**

## Manual verification needed

1. Confirm/rotate production admin credentials, then call `/api/v1/code/github/status`, `/api/v1/code/github/installations`, and `/api/v1/code/repositories`.
2. Add missing GitHub App event subscriptions (`installation`, `installation_repositories`).
3. Deploy the local webhook hardening commit, warm Render, then perform one safe ping redelivery and capture: GitHub delivery HTTP status/body, Render log line, and `webhook_events` row.
4. Add a Render worker, sandbox runner, artifact disk, and Redis only when those capabilities are genuinely required.
