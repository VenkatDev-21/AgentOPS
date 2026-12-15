# Scanner configuration

Code Intelligence runs third-party static and test tooling against repositories and
normalizes the output into findings. This document explains the registry, what is wired
into the worker today, and how to add a scanner.

**Honesty first:** in this build, findings can only be produced by the **demo fixture**
executor (replayed, recorded output) or by a **sandbox runner you provision**. Nothing
executes on the API host — a scan that cannot run is stored as `blocked` with a reason, it
is never faked.

---

## 1. The registry

Scanners are declared once in `backend/app/scanners/registry.py` as data, not code paths.
The worker, the API catalog (`GET /api/v1/code/scanners`) and this documentation all read
the same specs.

| Key | Name | Languages | Category | Command | Config files | Output | Network |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `ruff` | Ruff | python | lint | `ruff check --output-format=json .` | `pyproject.toml`, `ruff.toml`, `.ruff.toml` | json | no |
| `pyright` | Pyright | python | types | `pyright --outputjson` | `pyrightconfig.json`, `pyproject.toml` | json | no |
| `bandit` | Bandit | python | security | `bandit -r . -f json -q` | `pyproject.toml`, `.bandit` | json | no |
| `pytest` | pytest | python | tests | `pytest -q --junitxml=report.xml` | `pyproject.toml`, `pytest.ini`, `setup.cfg`, `tox.ini` | junit | no |
| `pip-audit` | pip-audit | python | dependencies | `pip-audit -f json` | — | json | **yes** |
| `eslint` | ESLint | javascript, typescript | lint | `npx --no-install eslint . -f json` | `.eslintrc*`, `eslint.config.js` | json | no |
| `tsc` | TypeScript compiler | typescript | types | `npx --no-install tsc --noEmit --pretty false` | `tsconfig.json` | text | no |
| `vitest` | Vitest | javascript, typescript | tests | `npx --no-install vitest run --reporter=json` | `vitest.config.ts`, `vite.config.ts` | json | no |
| `npm-audit` | npm audit | javascript, typescript | dependencies | `npm audit --json --omit=dev` | `package-lock.json`, `npm-shrinkwrap.json` | json | **yes** |
| `maven-test` | Maven tests | java | tests | `mvn -q -B test` | `pom.xml` | junit | no |
| `gradle-test` | Gradle tests | java | tests | `gradle test --console=plain` | `build.gradle`, `build.gradle.kts` | junit | no |
| `checkstyle` | Checkstyle | java | lint | `checkstyle -c /opt/checkstyle.xml -f sarif .` | `checkstyle.xml` | sarif | no |
| `spotbugs` | SpotBugs | java | security | `spotbugs -sarif -output spotbugs.sarif .` | `spotbugs-exclude.xml` | sarif | no |
| `pmd` | PMD | java | quality | `pmd check -f sarif -R category/java/bestpractices.xml .` | `pmd.xml` | sarif | no |

Network-required scanners (`pip-audit`, `npm-audit`) need an advisory database. A
sandbox's default network policy is **disabled**; allowing these tools egress is an
explicit, documented decision (see `SANDBOX_SECURITY.md`).

## 2. How a scan runs

```
trigger (manual API call or `push` webhook)
  → ScanJob queued with a dedupe key (repo, branch, commit, mode, scanners, time bucket)
  → worker claims the job (lease + attempt counting)
  → executor selected by job.execution_mode
  → one ScanExecution row per scanner (status, result_count, duration, raw output)
  → normalized findings ingested with fingerprint dedupe
  → job summary records created/updated counts and the per-scanner results
```

- **Manual:** `POST /api/v1/code/repositories/{id}/scans` with `execution_mode`,
  `branch`, optional `commit_sha`, optional scanner list (checkboxes in the UI) and a
  free-form reason.
- **Webhook:** a branch `push` enqueues a `sandbox`-mode scan automatically — but only
  when a sandbox runner exists; without one the delivery is recorded with a note and no
  job is created.
- **Cancel:** an operator can cancel a queued or running job
  (`POST /api/v1/code/scans/{id}/cancel`).

## 3. Execution modes

### `demo_fixture` — replayed, clearly labelled output

- Replays **recorded** scanner payloads for the repository's detected language
  (`backend/app/scanners/demo_fixtures.py`). It never executes repository code.
- Only repositories registered as demo (`is_demo`) accept this mode, and only when
  `CODE_DEMO_SCANS_ENABLED=true`.
- Every produced row is stamped `is_demo=true` and the UI badges it (DEMO chips, a demo
  notice stored on each execution and on the job summary).
- If none of the requested scanners has a fixture for the language, the job still
  completes with an explicit `skipped` execution — "No demo bundle matches the requested
  scanners for this language." It never invents findings.

### `sandbox` — real tools, isolated runner

- `SandboxExecutor` requires `SANDBOX_EXECUTION_ENABLED=true`, `SANDBOX_RUNNER_URL` and
  `SANDBOX_RUNNER_TOKEN`, then dispatches the scan plan to the isolated runner as
  `POST /v1/scan` with a bearer token. No repository code runs on the API host.
- Every pre-flight check and every transport failure is fail-closed: the job is recorded
  `blocked` with an explicit reason — `sandbox_disabled`, `sandbox_not_configured`,
  `runner_token_missing`, `repository_not_clonable`, `no_scanners_for_language`,
  `runner_unreachable` (connection error/timeout), `runner_error` (non-2xx reply) or
  `runner_response_invalid` (2xx body that is not a scan result).
- Blocked reasons are visible in the UI and in `ScanJob.blocked_reason` — the job never
  silently disappears and is never reported as a scan result.
- The runner contract (request/response JSON, runner obligations) and the threat model:
  see `SANDBOX_SECURITY.md`.

## 4. Normalization and dedupe

Every normalizer (`backend/app/scanners/normalizers.py`) maps tool output onto one shape:
rule id, category, severity, confidence, file path, line range, message, snippet,
remediation hint, scanner key.

Fingerprint = `sha256(scanner | rule_id | file_path | discriminator)` where the
discriminator is the whitespace-normalized snippet (capped at 200 chars) or, when a tool
reports no snippet, the start line. Line numbers are deliberately excluded from the
fingerprint when a snippet exists, so unrelated edits above a line do not create
duplicates.

Ingestion (`backend/app/scanners/ingest.py`) upserts on `(repository_id, fingerprint)`:

- new detection → `Finding` row (`open`) + `FindingOccurrence`;
- known detection → `last_seen_at`/`occurrence_count` updated + another occurrence;
- a `fixed` finding seen again → reopened with a `reopened` event in the finding's
  timeline (resolution is never silently overwritten).

## 5. Adding a scanner

1. Add a `ScannerSpec` to `DEFAULT_SCANNERS` (key, languages, category, command,
   config files, output format, network requirement).
2. Add a normalizer function and register it in `normalizer_for`.
3. If the scanner should be usable in demo mode, add a recorded bundle to
   `demo_fixtures.py` — clearly labelled as replayed output.
4. Nothing else changes: the API catalog, the scan-form checkboxes and the worker pick it
   up from the registry. No hardcoded tool names exist outside the registry and its
   normalizers.

## 6. Artifacts

Raw scanner output is stored twice: the normalized rows live in the database with
each `ScanExecution`, and, when `CODE_ARTIFACT_DIR` is set, the worker also writes a
`summary.json` plus each scanner's raw output to that directory, indexes the files in
`code_artifacts` (relative path, sha256, size) and purges entries older than
`CODE_ARTIFACT_RETENTION_DAYS`. The API serves them through
`/code/scans/{id}/artifacts` and `/code/artifacts/{id}`.

In the compose deployment the directory is the shared `code-artifacts` volume, mounted
at `/app/storage/code-intelligence` in both the worker (writer) and the API (reader).
The image pre-creates that directory owned by the non-root `app` user; a volume created
by an older image is `root`-owned and the worker then logs `artifact_store_failed` and
silently stores no files (the scan still succeeds — artifacts are auxiliary). Repair a
pre-existing volume once with:

```powershell
docker compose exec -u root worker chown -R app:app /app/storage/code-intelligence
```
