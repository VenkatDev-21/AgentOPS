# Scan worker setup

Scans are asynchronous. The API only creates queue records; a separate worker process
claims and executes them. This keeps HTTP requests fast and lets scan capacity scale
independently of the API.

The queue is **the database itself** (`scan_jobs`): no Redis, no external broker. Workers
coordinate through leases, which makes multi-worker deployments safe on PostgreSQL and
correct on a single-process SQLite dev setup.

---

## 1. Running the worker

```powershell
cd backend
.\.venv\Scripts\Activate.ps1

# claim and run a single job, then exit (cron-friendly)
.\.venv\Scripts\python.exe -m app.worker.scan_worker --once

# run continuously, polling every 2 seconds (CODE_WORKER_POLL_SECONDS default)
.\.venv\Scripts\python.exe -m app.worker.scan_worker --interval 2

# label the worker in logs (default: <hostname>:<pid>)
.\.venv\Scripts\python.exe -m app.worker.scan_worker --interval 2 --worker-id ci-worker-1
```

The worker needs the same environment as the API (it reads `Settings`, including
`DATABASE_URL`, `CODE_*` and `SANDBOX_*` values). In a second terminal next to
`uvicorn app.main:app --reload`, `--interval 2` is the intended development setup.

## 2. Queue semantics

| Mechanism | Behaviour |
| --- | --- |
| Claim | atomic `queued → running` claim stamped with `worker_id` and a lease |
| Lease | `CODE_SCAN_LEASE_SECONDS` (default 900). A running job whose lease expires is recoverable |
| Recovery | every worker start calls `recover_expired()`: jobs whose lease lapsed go back to `queued` |
| Attempts | `attempts` increments per claim; past `CODE_SCAN_MAX_ATTEMPTS` (default 2) the job is failed instead of retried |
| Dedupe | `dedupe_key = repo : branch : commit : mode : scanners : time-bucket`; an existing `queued`/`running` job with the same key is reused instead of duplicated. A job that reached a terminal state releases its slot, so re-scanning the same branch inside the bucket queues a new job instead of colliding |
| Cancel | operator endpoint flips a queued/running job to `cancelled`; the worker records it |
| Blocked | a job that cannot run (no sandbox) is stored as `blocked` with `blocked_reason` — it is a real terminal state, never a silent skip |

A crashed worker therefore loses nothing: its job's lease expires, another worker (or the
restarted one) recovers it, and `attempts` bounds the retry loop.

## 3. What the worker executes today

- `demo_fixture` jobs: replay recorded scanner output (see
  `SCANNER_CONFIGURATION.md`). Repositories must be registered as demo and
  `CODE_DEMO_SCANS_ENABLED=true`.
- `sandbox` jobs: dispatched to the configured runner over `POST /v1/scan` (see
  `SANDBOX_SECURITY.md` §4). Every failure is recorded `blocked` with the exact reason —
  `sandbox_disabled`, `sandbox_not_configured`, `runner_token_missing`,
  `repository_not_clonable`, `no_scanners_for_language`, `runner_unreachable`,
  `runner_error` (non-2xx from the runner) or `runner_response_invalid`.

When `CODE_ARTIFACT_DIR` is set, the worker writes each scanner's raw output to the
artifact volume, indexes it in `code_artifacts` (path, sha256, size) and purges entries
older than `CODE_ARTIFACT_RETENTION_DAYS`; the API exposes the stored files through
`/code/scans/{id}/artifacts` and `/code/artifacts/{id}`. The directory must be writable
by the container user (`app`): if it is not, the worker logs `artifact_store_failed` and
the scan still succeeds with no artifacts stored, because artifact storage is
treated as auxiliary. Each terminal scan also appends
a `scan.succeeded` / `scan.failed` / `scan.blocked` repository audit event, so completion
is visible in the audit stream without a requesting user.

**The worker never runs repository code in its own process.** That invariant is
structural (`executor_for` only hands back one of the two executors above) and covered by
tests.

## 4. Docker Compose

`docker-compose.yml` ships a `worker` service:

```yaml
worker:
  build: ./backend
  depends_on:
    backend:
      condition: service_healthy   # migrations run before the worker starts
  entrypoint: ["python", "-m", "app.worker.scan_worker", "--interval", "2"]
  environment: *backend-env        # same env as the API container
  volumes:
    - code-artifacts:/app/storage/code-intelligence
```

Scale out with:

```powershell
docker compose up --scale worker=4 --build
```

Each container claims jobs through the lease mechanism, so no global lock is needed.
PostgreSQL is the recommended queue backend for more than one worker (`docs/DATABASE_SETUP.md`).

## 5. Operations notes

- Logs are structured JSON with request/job context (`scan_worker_started`,
  `scan_completed`, `scan_blocked`, `scan_failed`).
- A worker needs no inbound network access; give it DB access and (later) sandbox-runner
  access only.
- To stop processing demo scans without stopping the worker, set
  `CODE_DEMO_SCANS_ENABLED=false` — new demo jobs are refused, queued jobs still drain.
