# Sandbox security

Repository code is **untrusted input**. Running `ruff`, `npm audit` or a test suite means
running arbitrary code from whoever can push to a repository. AgentOps therefore treats
isolated execution as a precondition, not a feature flag you can skip: without a real
sandbox, real scans do not run — and the platform says so plainly instead of degrading
into unsafe behaviour.

---

## 1. Current state (read this first)

| Piece | State |
| --- | --- |
| `SandboxExecutor` interface + gating | implemented (`backend/app/services/scan_execution.py`) |
| Remote **runner client** | implemented — dispatches `POST /v1/scan` over HTTP with a bearer token; contract-tested against `httpx.MockTransport`, never against a live runner |
| Blocked-job recording with explicit reasons | implemented and surfaced in the UI |
| Sandbox runner service/container image | **not provided** — operator infrastructure |

`SandboxExecutor.execute` never shells out. It raises `SandboxUnavailable` with one of:

| Reason | Meaning |
| --- | --- |
| `sandbox_disabled` | `SANDBOX_EXECUTION_ENABLED` is false. Repository code is never executed on the API host. |
| `sandbox_not_configured` | `SANDBOX_RUNNER_URL` is not set. |
| `runner_token_missing` | No `SANDBOX_RUNNER_TOKEN`; the runner must authenticate its callers. |
| `repository_not_clonable` | The repository has no `clone_url`, so there is nothing to clone. |
| `no_scanners_for_language` | No registered scanner covers the repository's language. |
| `runner_unreachable` | The HTTP call itself failed (DNS, connection, timeout). |
| `runner_error` | The runner replied with a non-2xx status; the body is kept as diagnostic detail. |
| `runner_response_invalid` | A 2xx reply did not contain a `runs` list. |

The job ends as `blocked` with that reason; the scan-center UI shows
"Blocked: <reason> — the job never ran; nothing was recorded as a scan result."
Nothing is simulated, and a blocked job contributes **no findings**.

## 2. Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `SANDBOX_EXECUTION_ENABLED` | `false` | master switch; leaving it off is the safe default |
| `SANDBOX_RUNNER_URL` | unset | base URL of the isolated runner service |
| `SANDBOX_RUNNER_TOKEN` | unset | bearer token for the runner API |
| `SANDBOX_IMAGE` | `agentops-scanner:local` | container image the runner should execute |
| `SANDBOX_TIMEOUT_SECONDS` | `900` | hard wall-clock limit per scanner run |
| `SANDBOX_MEMORY_MB` | `2048` | memory cap per container |
| `SANDBOX_CPU_LIMIT` | `2.0` | CPU cap per container |
| `SANDBOX_NETWORK_DISABLED` | `true` | default egress policy for scan containers |

Capabilities reporting (`GET /api/v1/code/capabilities`) derives `sandbox_execution`
from these values and states the reason verbatim in the UI, so an operator can always see
whether scans can actually run.

## 3. Threat model

| Threat | Required control |
| --- | --- |
| Malicious code executes with host privileges | container launched by a **dedicated runner host**, rootless (no docker socket on the API or worker), non-root user inside |
| Repository code reads secrets | no host mounts, no env inheritance: the runner injects only the workspace path and scanner command |
| Repository code attacks the network | egress disabled by default (`SANDBOX_NETWORK_DISABLED=true`); allow-list openings are per-scanner and documented (e.g. advisory DBs for `pip-audit`/`npm-audit`) |
| Resource exhaustion / fork bombs | CPU, memory and wall-clock caps enforced by the runner, not by trust |
| Persistence between scans | ephemeral workspace: fresh container per scan, workspace destroyed afterwards |
| Cross-tenant contamination | one workspace per scan job; no shared writable state between organizations |
| Artifact tampering | outputs returned over the runner API, checksummed, stored per organization; never written by the container to shared paths |
| Credential exfiltration | GitHub installation tokens are never placed inside scan containers; the scanner only reads the workspace |

## 4. The runner contract the client already speaks

If you provision infrastructure, the runner service must implement this contract
(`backend/app/services/scan_execution.py`).

**Request** — `POST {SANDBOX_RUNNER_URL}/v1/scan`, `Authorization: Bearer
{SANDBOX_RUNNER_TOKEN}`, JSON body:

```json
{
  "job_id": "uuid",
  "repository": {"clone_url": "...", "full_name": "org/repo", "branch": "main", "commit": null},
  "scanners": [{"key": "ruff", "command": ["ruff", "check", ...], "produces": "json", "version_command": ["ruff", "--version"]}],
  "limits": {"timeout_seconds": 900, "memory_mb": 2048, "cpu": 2.0, "network_disabled": true},
  "image": "agentops-scanner:local"
}
```

**Response** — HTTP 2xx with one record per scanner:

```json
{"runs": [{"scanner": "ruff", "status": "succeeded", "exit_code": 0, "duration_ms": 811,
           "scanner_version": "ruff 0.5.1", "output": "<raw tool output>",
           "workspace_paths": ["pyproject.toml", "app/main.py"], "error": null}]}
```

The runner service must:

1. accept that payload; there is no per-scanner endpoint to call;
2. start a **fresh, rootless, network-restricted container** per execution from
   `image`;
3. enforce the resource and time limits itself;
4. report the observed tool version in `scanner_version`, the raw output in `output`
   (the worker parses it) and the files it saw in `workspace_paths` (used for manifest
   detection);
5. destroy the container and workspace regardless of outcome (timeout, crash, success);
6. never expose a docker socket, host filesystem or metadata service to the container;
7. authenticate callers with the bearer token and be reachable only from the worker.

Anything less is not a sandbox, and the executor records the job `blocked` instead of
running anything.

## 5. Non-negotiable invariants (already enforced in code)

1. The API process never executes repository code.
2. The worker process never executes repository code — it may only dispatch to a runner.
3. A scan that cannot run is recorded `blocked` with a reason; it is never reported as a
   completed scan and never produces findings.
4. Demo fixtures are the only source of findings without a sandbox, and every row they
   produce is stamped and badged as demo.
5. Patch validation follows the same rule: without a sandbox, a patch proposal stays in
   `pending_validation` or is explicitly marked `validation_failed`/`blocked` — and the
   approval UI makes "tests were not executed" an explicit acknowledgement before an
   approve without validation evidence is recorded.
