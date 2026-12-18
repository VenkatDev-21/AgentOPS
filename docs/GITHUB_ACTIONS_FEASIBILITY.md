# GitHub Actions Feasibility for AgentOPS Intelligence

**Research / access date:** 2026-12-15  
**Status:** Local research and design analysis only. No workflow was created, modified, or triggered. No GitHub App permission, webhook, secret, or production setting was changed.  
**Related documents:** `docs/GITHUB_ACTIONS_SECURITY_REVIEW.md`, `docs/FREE_TIER_COST_ESTIMATE.md`, `docs/PHASE_2_VERIFICATION_REPORT.md`

## 1. Purpose and scope

This document evaluates whether GitHub Actions can replace or supplement the continuously running paid worker that AgentOPS does not currently have, under a zero-budget constraint. It compares three architectures:

- **Architecture A** — AgentOPS backend dispatches a GitHub Actions workflow through the GitHub API.
- **Architecture B** — GitHub Actions receives repository events and sends scan results back to AgentOPS.
- **Architecture C** — GitHub Actions runs safe static analysis, sends findings to AgentOPS, and AgentOPS uses Gemini for investigation and explanations.

The analysis is based on the current local working tree (`clean-main` at `5088c1b` plus uncommitted Phase 2 changes), official GitHub documentation, and verified free-tier documentation for Render, Vercel, and Gemini. No production probe or live GitHub workflow execution was performed.

> **Important:** Nothing in this document is implemented. Architecture A, B, and C are feasibility options only. The repository has no `.github/workflows` directory at the time of this audit.

## 2. Verified facts vs assumptions

### 2.1 Verified facts (current repository and official documentation)

| Fact | Evidence |
| --- | --- |
| AgentOPS has webhook ingestion for `push`, `pull_request`, `installation`, and `installation_repositories`; push events enqueue or block scan jobs and do not execute scans. | `backend/app/services/github_service.py` (`handle_webhook`, `_dispatch`, `_on_push`), `backend/app/services/scan_queue.py`, `backend/tests/test_github_push_events.py` |
| Sandbox execution is disabled by default; `settings.sandbox_available` requires execution enablement, runner URL, and runner token. | `backend/app/core/config.py`, `backend/app/services/scan_queue.py`; Phase 2 verification |
| No worker is declared in the checked-in Render blueprint; no sandbox runner host/service exists in the repository. | `render.yaml`, `docs/GITHUB_INTEGRATION_VERIFICATION.md`, `docs/PRODUCTION_READINESS_GAPS.md` |
| No `.github/workflows` directory exists. | Repository inspection |
| GitHub App integration currently uses installation tokens (RS256 JWT exchange) and webhook HMAC verification; webhook processing is organization-scoped with delivery dedupe. | `backend/app/services/github_service.py`, `backend/tests/test_github_repository_sync.py`, `backend/tests/test_github_install_state.py` |
| GitHub Free includes `$12 USD/month` of GitHub Actions compute (roughly 2,000 standard Linux 2-core minutes at `$0.006/min`), `500 MB` artifact storage shared with GitHub Packages, and `10 GB` cache storage per repository. Standard GitHub-hosted runners are free for public repositories; private/internal repository usage draws from included compute and storage. | <https://docs.github.com/en/billing/concepts/product-billing/github-actions> (accessed 2026-12-15) |
| `workflow_dispatch` and `repository_dispatch` workflows must exist on the default branch to be triggered; `repository_dispatch` accepts an `event_type` (≤100 chars) and `client_payload` (max 10 top-level properties, <64 KB). | <https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows>, <https://docs.github.com/en/rest/repos/repos#create-a-repository-dispatch-event> (accessed 2026-12-15) |
| `GITHUB_TOKEN` is unique per job, scoped to the repository, and expires when the job ends (or after 24 hours for self-hosted runners). Events triggered by `GITHUB_TOKEN` do not create new workflow runs, except `workflow_dispatch` and `repository_dispatch`. | <https://docs.github.com/en/actions/concepts/security/github_token> (accessed 2026-12-15) |
| GitHub recommends least-privilege `permissions`, pinning third-party actions to full-length commit SHAs, not using `pull_request_target` with untrusted checkout, and treating artifacts from forks/other workflows as untrusted. | <https://docs.github.com/en/actions/reference/security/secure-use> (accessed 2026-12-15) |
| GitHub-hosted runners are fresh VMs per job (except single-CPU shared containers) and are ephemeral, but GitHub documentation does not describe them as a complete security sandbox for arbitrary untrusted code. | <https://docs.github.com/en/actions/concepts/runners/github-hosted-runners> (accessed 2026-12-15) |
| Concurrency groups allow one running and one pending run by default; `queue: max` allows up to 100 pending runs; `cancel-in-progress` cancels a running job; FIFO order is based on wait start, not dispatch time. | <https://docs.github.com/actions/how-tos/writing-workflows/choosing-when-your-workflow-runs/control-the-concurrency-of-workflows-and-jobs> (accessed 2026-12-15) |
| OIDC lets a workflow obtain a short-lived JWT with claims such as `repository`, `repository_id`, `repository_owner`, `run_id`, `sha`, `ref`, `event_name`, and `iss`. | <https://docs.github.com/en/actions/concepts/security/openid-connect> (accessed 2026-12-15) |
| Render Free web services spin down after 15 minutes without inbound traffic, take about one minute to spin up, provide 0.1 CPU / 512 MB, have ephemeral filesystems, and do not list free background workers. | <https://render.com/docs/free> (accessed 2026-12-15) |
| Vercel Hobby is limited to personal, non-commercial use under Vercel's terms and has monthly usage limits. | <https://vercel.com/docs/plans/hobby>, <https://vercel.com/legal/terms> (accessed 2026-12-15) |
| Gemini API has a free tier for eligible models, but free-tier limits vary by model and project and content may be used to improve Google products. | <https://ai.google.dev/gemini-api/docs/pricing>, <https://ai.google.dev/gemini-api/docs/rate-limits> (accessed 2026-12-15) |

### 2.2 Assumptions (not verified in production)

- AgentOPS continues to use a single GitHub App installation per organization and stores one `GithubInstallation` row per `(organization_id, installation_id)`.
- A future workflow would be added to the scanned repository's default branch; without that, `workflow_dispatch` and `repository_dispatch` cannot start it.
- The backend's public HTTPS endpoint (`https://agentops-intelligence-api.onrender.com`) is reachable from GitHub-hosted runners, subject to Render cold starts.
- The current configured PostgreSQL provider's free-tier terms have not been independently verified in this audit; `docs/FREE_TIER_COST_ESTIMATE.md` treats Render Free Postgres limits as a reference and flags the provider as an assumption.
- No live Gemini call or live PR creation was performed; all LLM/PR evidence is from offline mocked tests.

## 3. Current baseline (without GitHub Actions)

```mermaid
flowchart LR
    GH[GitHub repository events] -->|Webhook HMAC| API[AgentOPS FastAPI on Render Free]
    API --> DB[(PostgreSQL)]
    API --> Q[Scan jobs queue]
    Q -. no deployed worker .-> W[Worker / sandbox runner not deployed]
    API -->|Installation token| GHAPI[GitHub REST API]
    API -->|Gemini REST| GEM[Gemini API]
    FE[Vercel Hobby frontend] --> API
```

- Push webhooks are acknowledged, and a scan job is created as `queued` or `blocked` depending on sandbox availability.
- Without a worker and sandbox runner, no real repository scan executes; blocked jobs are recorded truthfully (`sandbox_not_configured`).
- LLM integration and PR creation paths are tested offline with mocked HTTP clients, not live-verified end to end.

## 4. Architecture diagrams

### 4.1 Architecture A — AgentOPS dispatches a GitHub Actions workflow

```mermaid
sequenceDiagram
    participant GH as GitHub Webhook
    participant API as AgentOPS Backend
    participant DB as PostgreSQL
    participant GHA as GitHub Actions Workflow
    participant Repo as Target Repository

    GH->>API: push / manual scan request
    API->>DB: validate repo, installation, org; create scan job
    API->>GH: POST workflow dispatch (installation token)
    GH->>GHA: Start workflow on target repo default branch
    GHA->>Repo: Checkout / static analysis
    GHA->>API: Optional callback with run metadata + findings
    API->>DB: Validate claims, dedupe, store findings
```

**Feasibility notes**

- Requires GitHub App `Actions: write` permission (workflow dispatch) or `Contents: write` for repository dispatch, plus a workflow committed to the target repository's default branch.
- Dispatch exposes the scanned repository to an AgentOPS-controlled trigger; the workflow must not receive backend secrets.
- `workflow_dispatch` inputs support at most 25 top-level properties and a 65,535-character payload; `repository_dispatch` supports `event_type` ≤100 chars and `client_payload` <64 KB.
- Results are not reliably returned by the dispatch API itself; polling the workflow run/artifacts or a callback is required.

### 4.2 Architecture B — GitHub Actions receives repository events and sends results to AgentOPS

```mermaid
sequenceDiagram
    participant GH as GitHub Event
    participant GHA as GitHub Actions Workflow
    participant Repo as Target Repository
    participant API as AgentOPS Backend
    participant DB as PostgreSQL

    GH->>GHA: push / pull_request event (workflow on default branch)
    GHA->>Repo: Checkout PR merge ref / commit (untrusted)
    GHA->>GHA: Safe static analysis, least-privilege GITHUB_TOKEN
    GHA->>API: Signed or OIDC-authenticated findings callback
    API->>DB: Validate repo id, installation, org, run id, sha; dedupe
    API->>DB: Store findings / create investigation
```

**Feasibility notes**

- Repository events (e.g., `push`, `pull_request`) trigger workflows configured in the repository itself; AgentOPS cannot install a workflow into arbitrary repositories without `Workflows: write` or manual repo changes.
- For private repositories, workflow runs consume the repository owner's included Actions minutes/storage.
- Callback authentication must use OIDC and/or signed payloads; backend must validate `repository_id`, installation/org ownership, `run_id`, `run_attempt`, and `sha`.
- A workflow result is not proof that the scan was complete or secure.

### 4.3 Architecture C — GitHub Actions static analysis + AgentOPS backend + Gemini

```mermaid
flowchart LR
    subgraph Repo[Scanned Repository]
        WF[GitHub Actions workflow: deterministic static analysis]
    end
    WF -->|OIDC token / signed findings payload| API[AgentOPS Backend on Render Free]
    API -->|Validate org, repo, run, sha, dedupe| DB[(PostgreSQL)]
    API -->|Bounded prompts| GEM[Gemini API Free Tier]
    GEM --> API
    API --> UI[AgentOPS UI on Vercel Hobby]
```

**Feasibility notes**

- This is Architectures B and A combined: GitHub Actions performs only safe, deterministic static analysis; AgentOPS owns normalization, dedupe, investigation orchestration, and LLM explanation.
- Keeps backend secrets (Gemini key, GitHub App private key, webhook secret) out of repository workflows.
- Gemini calls are made only by AgentOPS backend with server-side prompt/context controls, preserving usage records and audit history.
- Free-tier caveats: Render Free cold start/spin-down, no deployed background worker, Gemini free-tier rate/data-use limits, Actions compute/storage limits.

## 5. Architecture comparison matrix

| Dimension | Architecture A (backend → workflow dispatch) | Architecture B (workflow events → AgentOPS) | Architecture C (Actions static analysis + AgentOPS + Gemini) |
| --- | --- | --- | --- |
| Public repository support | Feasible; workflow must exist on default branch; standard runners free | Feasible; events trigger repo workflow | Feasible; best zero-budget candidate |
| Private repository support | Feasible but uses included private minutes/storage; dispatch requires `Actions: write` | Feasible but uses owner's included minutes/storage | Feasible with same limits; private repo fork/workflow behavior must be reviewed |
| Free-tier feasibility | Limited: `$12/month` included compute (~2,000 Linux 2-core minutes), `500 MB` artifacts; no payment method -> blocked at quota | Limited: same compute/artifact limits; public repos standard runners free | Limited but feasible for demo/light static analysis within included compute and Gemini free tier |
| Required GitHub App permissions | `Actions: write` (workflow dispatch) or `Contents: write` (repository dispatch); Metadata read; repo contents read | Usually repo workflow runs use `GITHUB_TOKEN`; AgentOPS needs Metadata read, Contents read, Pull requests write for existing features; no backend dispatch permission needed | Existing permissions plus no extra Actions permission if workflow lives in repo and pushes results out; backend only receives callbacks |
| Required workflow permissions | Triggering token needs Actions write; workflow itself `contents: read` minimal, job-level permissions | Workflow `contents: read`, `pull-requests: read` (if needed), no write unless posting comments/checks; `id-token: write` only for OIDC callback | Same as B plus `id-token: write` for OIDC; no secrets exposed |
| Authentication / callback security | Backend uses installation token; if callback exists, must validate run metadata and dedupe | Callback needs OIDC JWT validation and/or HMAC; never shared static secret in repo; replay/duplicate protection | OIDC preferred; backend validates `repository_id`, `installation_id`, org ownership, `run_id`, `sha`; payload untrusted |
| Multi-organization isolation | Must map dispatch to the org-owned installation and repository; never trust caller-supplied org id | Callback must map repo/installation to owning org; reject mismatches and suspended/revoked installations | Same strict org ownership checks before storing findings or invoking Gemini |
| Retry / duplicate-event handling | Backend job dedupe + workflow run idempotency; dispatch retries can create duplicate runs unless deduped | GitHub delivery dedupe + backend callback idempotency keyed by run/attempt/sha; workflow concurrency group | Same as B; Gemini investigation deduped per finding/run |
| Workflow concurrency | Use `concurrency` group per repo/ref; default queue 1 pending, max 100; `cancel-in-progress` may lose results | Same; use per-repo/ref group; do not combine `queue: max` with `cancel-in-progress` | Same; avoid duplicate investigations on canceled/superseded runs |
| Artifact handling | Poll workflow artifacts via API or callback; artifacts untrusted; 500 MB limit on Free, retention default 90 days | Upload artifacts only if needed; parse as untrusted data; delete/minimize; do not trust artifact content as proof | Prefer JSON callback payload; artifacts untrusted and size-limited |
| Operational complexity | Medium-high: new permission, workflow must exist in repo, dispatch + polling/callback | Medium: workflow per repo, callback auth, event filtering, fork PR review | Medium: combines workflow + callback + backend/Gemini; highest value for demo |
| Security risks | Token scope, workflow injection if repository-controlled workflow runs with elevated events, forged callbacks | Untrusted PR code, malicious workflow changes, callback forgery/replay, artifact tampering, fork approval | Same + prompt injection from untrusted findings into Gemini prompts; needs input sanitization and bounded prompts |
| Requires paid infrastructure? | Not for light use within Free quotas; overage/paid larger runners/private limits require payment | Same; private repos limited by included minutes/storage; no guaranteed SLA | Same; true continuous worker / dedicated secure runner / commercial hosting requires paid infrastructure |

## 6. Research findings (official documentation, accessed 2026-12-15)

### 6.1 GitHub Actions usage limits and billing

Sources:  
- <https://docs.github.com/en/billing/concepts/product-billing/github-actions>  
- <https://docs.github.com/en/actions/reference/limits>

Verified facts:

- GitHub Free includes `$12 USD/month` of Actions compute. Example billing rate: standard Linux 2-core `$0.006/minute` (roughly 2,000 included minutes). Linux 1-core `$0.002/min`; Linux 2-core ARM `$0.005/min`; Windows `$0.010/min`; macOS `$0.062/min`.
- GitHub Free includes `500 MB` artifact storage shared with GitHub Packages, and `10 GB` Actions cache per repository. Storage overage: artifacts `$0.25/GB-month`; cache `$0.07/GB-month`.
- Without a payment method, usage is blocked once included quota is consumed.
- Standard GitHub-hosted runners on public repositories are free. Self-hosted runners are free. Larger runners are billed even on public repositories.
- Limits: a workflow run can run up to 35 days; a GitHub-hosted job up to 6 hours (self-hosted up to 5 days); matrix up to 256 jobs; 50 re-runs per workflow run; workflow file up to 500 KB; Free plan concurrency up to 20 jobs (macOS max 5); max 100 queued runs per concurrency group; 1,000 REST requests/hour/repo for `GITHUB_TOKEN`; GitHub App installation rate limit minimum 5,000 requests/hour, scaling with repos/users.

### 6.2 Public vs private repository usage

- Public repositories: standard GitHub-hosted runners are free of charge.
- Private repositories: standard runners draw from the account/organization included compute (`$12/month` for Free) and artifact storage (`500 MB`); once consumed, usage is blocked without a payment method.
- Private-repository forks: workflows on pull requests from forks are limited/restricted; repository settings control whether fork workflows run, and first-time contributors may require approval.

### 6.3 `workflow_dispatch` and `repository_dispatch`

Sources:  
- <https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows>  
- <https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event>  
- <https://docs.github.com/en/rest/repos/repos#create-a-repository-dispatch-event>

- Both require the workflow file to exist on the repository's default branch.
- `workflow_dispatch`: `POST /repos/{owner}/{repo}/actions/workflows/{workflow_id}/dispatches`; `ref` required; up to 25 top-level inputs; total payload up to 65,535 characters; response includes `workflow_run_id`, `run_url`, and `html_url`. Requires a token with access; GitHub App permission table lists workflow dispatch under **Actions: write**.
- `repository_dispatch`: `POST /repos/{owner}/{repo}/dispatches`; `event_type` ≤100 characters; `client_payload` max 10 top-level properties and total payload under 64 KB; returns 204/404/422. GitHub App permission table lists repository dispatch under **Contents: write**.
- Neither dispatch API executes code itself; it only requests a workflow run on the target repository's default-branch workflow.

### 6.4 `GITHUB_TOKEN` permissions and least privilege

Source: <https://docs.github.com/en/actions/concepts/security/github_token> and <https://docs.github.com/en/actions/reference/security/secure-use>

- `GITHUB_TOKEN` is a unique installation access token per job, scoped to the repository, expiring at job end (max 6 hours for hosted runners; up to 24 hours on self-hosted).
- Recommended default: declare explicit `permissions` in the workflow (`contents: read` unless more is required) and grant write permissions only at the job/step level that needs them.
- Events created by `GITHUB_TOKEN` do not trigger new workflow runs, except `workflow_dispatch` and `repository_dispatch` (always trigger) and certain pull-request approval events.
- Do not pass `GITHUB_TOKEN` or other secrets to untrusted code or to steps that execute PR code.

### 6.5 GitHub-hosted runner isolation and limitations

Source: <https://docs.github.com/en/actions/concepts/runners/github-hosted-runners>

- Each GitHub-hosted runner job generally runs on a fresh VM (except single-CPU shared containers); Linux runners are hosted on Azure/AWS; images are updated weekly.
- Runner continuity: a runner not queued within 30 minutes is discarded; a queued run not processed within 45 minutes is discarded.
- Nested virtualization is experimental/not officially supported.
- **Do not claim** GitHub-hosted runners are a complete sandbox for arbitrary untrusted code. They are CI runners with repository credentials and network access; untrusted build/test code can exfiltrate data or abuse network if given sensitive context.

### 6.6 Fork pull request security

Source: <https://docs.github.com/en/actions/how-tos/manage-workflow-runs/approve-runs-from-forks> and <https://docs.github.com/en/actions/reference/security/secure-use>

- Workflows triggered by pull requests from forks run with a read-only `GITHUB_TOKEN` and without repository secrets (except `GITHUB_TOKEN`); first-time contributors may need maintainer approval.
- Maintainers with write access can approve fork workflow runs; runs awaiting approval for more than 30 days expire/fail.
- Fork workflows can be triggered by untrusted code; never expose backend secrets, deployment credentials, or write tokens to them.
- For private repositories, fork workflow behavior depends on repository settings; Dependabot PRs are treated like fork PRs.

### 6.7 `pull_request` vs `pull_request_target`

Sources:  
- <https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows>  
- <https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target>

- `pull_request` runs in the context of the PR merge commit; for forks it gets a read-only token and no secrets. It is the safe default for validating PR code.
- `pull_request_target` runs in the context of the base repository's default branch and can be given write tokens/secrets. GitHub explicitly warns not to build or run untrusted PR code with `pull_request_target`.
- GitHub documentation (current as of access date) notes a default policy blocking `pull_request_target` in public repositories for affected repositories, with enforcement dates; it does not replace private/internal repository policies or existing custom policies.
- Do not use `pull_request_target` to check out or execute PR head/merge code, fetch PR code manually, or download/execute artifacts from untrusted workflows.

### 6.8 Third-party Action SHA pinning

Source: <https://docs.github.com/en/actions/reference/security/secure-use>

- Pin third-party actions to a full-length commit SHA; tags are movable and can be retargeted.
- Verify the SHA comes from the upstream action repository, not a fork.
- Review action source and permissions; prefer first-party/verified actions and minimal permissions.
- Enable Dependabot/CodeQL/secret scanning/CODEOWNERS where available (free for public repositories; some features vary for private).

### 6.9 Workflow artifacts and untrusted data

Sources:  
- <https://docs.github.com/en/actions/concepts/workflows-and-actions/workflow-artifacts>  
- <https://docs.github.com/en/actions/reference/security/secure-use>

- Artifacts persist after a job and can be shared between jobs via `upload-artifact`/`download-artifact`; they are deleted with the workflow run.
- GitHub advises treating artifacts from forks and other workflows as untrusted input; artifacts can be tampered with or contain crafted filenames/content.
- Never download an artifact and execute it in a privileged workflow; validate content and enforce size/type limits.
- Artifacts count toward storage limits (500 MB included on Free); retention default is 90 days (configurable).

### 6.10 Concurrency, retries, and callback authentication

Sources:  
- <https://docs.github.com/actions/how-tos/writing-workflows/choosing-when-your-workflow-runs/control-the-concurrency-of-workflows-and-jobs>  
- <https://docs.github.com/en/actions/concepts/security/openid-connect>

- `concurrency.group` is case-insensitive; one run runs and one is pending by default. `queue: max` allows up to 100 pending runs; `cancel-in-progress: true` cancels a running run. `queue: max` and `cancel-in-progress` cannot be combined; ordering is based on wait start, not dispatch time.
- GitHub redelivers webhooks; implementations must dedupe deliveries (AgentOPS already dedupes webhook `X-GitHub-Delivery` IDs).
- Callback authentication options:
  - **Preferred:** GitHub OIDC (`id-token: write`) gives the workflow a short-lived JWT; backend validates signature/issuer (`https://token.actions.githubusercontent.com`), audience, and claims (`repository_id`, `repository_owner_id`, `run_id`, `run_attempt`, `sha`, `event_name`, `ref`), then maps repository/installation to the owning organization.
  - **Alternative:** HMAC-signed callback payload with rotation; never embed a static backend secret in repository workflow files.
- Validate `repository_id`, `installation_id`, organization ownership, workflow `run_id`, `run_attempt`, and commit `sha` on the backend. Reject mismatches, inactive/suspended/revoked installations, and unknown/removed repositories.
- Prevent replay with nonce/JTI tracking for OIDC or timestamp + signature + idempotency key; dedupe callbacks by `(repository_id, run_id, run_attempt, sha, payload_hash)`.
- Do not treat a successful workflow run or callback as proof that a scan is complete, secure, or free of false negatives; store workflow status separately from scan/finding status.

## 7. Classification of options

### Free and feasible now

- Current webhook ingestion → AgentOPS backend → `queued`/`blocked` scan job flow (already implemented; no runner execution).
- Local/offline tests and mocked Gemini integration.
- Deterministic static analysis inside a public repository's GitHub Actions workflow on standard runners (free for public repos) with a callback to AgentOPS (callback validation still needs implementation).
- OIDC-authenticated callback design (not implemented yet).
- Gemini free-tier explanations for synthetic/demo findings within per-model free limits.

### Free but limited

- Private repository GitHub Actions usage: capped by GitHub Free `$12/month` compute (~2,000 Linux 2-core minutes) and `500 MB` artifact storage; no payment method means hard block at quota.
- Render Free backend: 750 instance-hours/workspace/month, spin-down after 15 minutes idle, ~1 minute cold start, 0.1 CPU/512 MB, ephemeral disk, no free background worker listed.
- Vercel Hobby: usage limits; personal/non-commercial use only under Vercel terms; Vercel may use Hobby content to train AI/ML models and disable Hobby projects; not appropriate for commercial production.
- Gemini free tier: rate limits vary by model/project; free-tier content may be used to improve Google products; paid tier pricing applies beyond free (e.g., `gemini-3.8-flash` listed paid input `$0.75/1M` through 2026-12-31, `$1.50/1M` from 2027-01-01; output `$3.75/1M` → `$7.50/1M`).
- Existing PostgreSQL free tier: must verify provider; Render Free Postgres is 1 GB, expires 30 days after creation, 14-day grace, no backups.
- GitHub App installation tokens and webhook handling (existing code).

### Requires paid infrastructure

- Continuously running background worker (Render free plan does not include background workers; no always-on free worker with SLA).
- Dedicated isolated secure sandbox runner for arbitrary untrusted repository code, private repository clone credentials, network egress controls, and production isolation.
- Larger GitHub-hosted runners, additional Actions minutes/storage, private-repo-heavy CI.
- Paid Render instance/background worker for always-on behavior and persistent disks.
- Paid PostgreSQL with backups/HA/pooling beyond free limits.
- Vercel Pro for commercial use and higher limits (Vercel Hobby is non-commercial).
- Paid Gemini tier for guaranteed quotas, higher limits, or non-training data terms (verify current terms before relying on them).
- Production-grade observability, WAF/rate limiting, and compliance controls as needed.

### Unsafe or not recommended

- Using `pull_request_target` to check out or execute untrusted PR code with secrets/write tokens.
- Passing backend secrets (Gemini key, GitHub App private key, webhook secret, database URL) into repository workflows or untrusted PR jobs.
- Trusting `GITHUB_TOKEN` with broad write permissions by default.
- Using unpinned tags (e.g., `@main`, `@v1`) for third-party actions.
- Accepting unauthenticated callbacks or trusting payload-supplied organization/repository IDs without cross-checking GitHub installation ownership.
- Treating a green workflow run as proof that a scan was complete/secure.
- Claiming GitHub-hosted runners are a complete sandbox for arbitrary untrusted code.
- Executing artifacts or PR code in privileged workflows (`workflow_run` with checkout of untrusted head).
- Using Vercel Hobby for commercial production given its non-commercial terms and AI-training clause.

## 8. Recommended architecture under zero budget

**Recommendation:** Keep the current webhook → AgentOPS backend → scan job path as the system of record. If GitHub Actions is added, adopt a constrained **Architecture C** for public repositories/demo use only:

1. A workflow committed to the scanned repository's default branch runs safe, deterministic static analysis on `push`/`pull_request` with `permissions: contents: read` (plus `id-token: write` only for OIDC callback).
2. The workflow sends normalized findings metadata to AgentOPS via an OIDC-authenticated callback (or AgentOPS polls the workflow run/artifacts via installation token).
3. AgentOPS validates repository ID, installation ID, organization ownership, workflow run ID, run attempt, and commit SHA; dedupes callbacks; stores findings; never treats workflow success as scan completeness proof.
4. AgentOPS invokes Gemini for explanations/investigation only on the backend, with bounded prompts and usage recording; no Gemini key or GitHub App private key is exposed to repository workflows.
5. No untrusted PR code is executed with privileged secrets; no `pull_request_target` execution of PR code.

Architecture A (backend dispatches workflow) is feasible only if the target repository already has an appropriate workflow on its default branch and the GitHub App is granted `Actions: write`. Architecture B without static-analysis split is riskier because it encourages relying on repository workflows as the trigger/execution layer and requires callback hardening.

**Why not replace the worker entirely:** GitHub Actions can run bounded, event-driven static analysis, but it cannot provide an always-on queue worker, arbitrary untrusted code sandboxing, guaranteed delivery/SLA, or long-running investigations. Render Free cannot run a background worker and spins down; Gemini free tier has rate limits. The current queued/blocked job design already fails closed and is the correct baseline.

## 9. Implementation prerequisites (not yet done)

1. Commit/review Phase 2 changes after approval; apply migration `c4d9e7a21f05` in a controlled environment (not done here).
2. Add a backend callback endpoint with OIDC JWT verification (issuer `https://token.actions.githubusercontent.com`, audience, signature via GitHub JWKS), claim validation, idempotency/replay protection, rate limiting, and audit logging.
3. Map `repository_id` → internal repository → `installation_id`/organization; reject mismatches or inactive installations.
4. Define and version a minimal findings JSON schema; validate size/schema; sanitize before persistence and before prompting Gemini.
5. Add a sample workflow only in a separate, explicitly approved change (not in this task); pin actions to full commit SHAs; least-privilege permissions; no secrets.
6. Ensure AgentOPS can resolve workflow run/artifacts via installation token (if polling) or verify OIDC callback; test with mocked GitHub/OIDC layers.
7. Budget/rate-limit controls for Gemini; verify paid/free tier behavior and data-use terms.
8. Operational runbook for Actions quota exhaustion, Render cold start, callback failures, duplicate deliveries, and incident rollback.

## 10. What is not implemented yet

- No `.github/workflows` files.
- No workflow dispatch call from AgentOPS.
- No OIDC/callback verification endpoint or replay protection.
- No findings ingestion API from GitHub Actions.
- No workflow run/artifact polling service.
- No GitHub App `Actions: write` or `Workflows: write` permission changes.
- No private repository clone credential path for runners.
- No live GitHub Actions run, live Gemini run, or live PR creation was executed.
- No production deployment or migration was performed.

## 11. Sources (accessed 2026-12-15)

- GitHub Actions billing and usage: <https://docs.github.com/en/billing/concepts/product-billing/github-actions>
- GitHub Actions limits: <https://docs.github.com/en/actions/reference/limits>
- Events that trigger workflows: <https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows>
- Secure use reference: <https://docs.github.com/en/actions/reference/security/secure-use>
- Securely using `pull_request_target`: <https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target>
- GitHub-hosted runners: <https://docs.github.com/en/actions/concepts/runners/github-hosted-runners>
- `GITHUB_TOKEN`: <https://docs.github.com/en/actions/concepts/security/github_token>
- Approve runs from forks: <https://docs.github.com/en/actions/how-tos/manage-workflow-runs/approve-runs-from-forks>
- Workflow artifacts: <https://docs.github.com/en/actions/concepts/workflows-and-actions/workflow-artifacts>
- Concurrency: <https://docs.github.com/actions/how-tos/writing-workflows/choosing-when-your-workflow-runs/control-the-concurrency-of-workflows-and-jobs>
- OIDC: <https://docs.github.com/en/actions/concepts/security/openid-connect>
- Workflow dispatch REST: <https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event>
- Repository dispatch REST: <https://docs.github.com/en/rest/repos/repos#create-a-repository-dispatch-event>
- GitHub App permissions: <https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps> and <https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app>
- Render Free: <https://render.com/docs/free>
- Vercel Hobby: <https://vercel.com/docs/plans/hobby>
- Vercel fair use: <https://vercel.com/docs/limits/fair-use-guidelines>
- Vercel Terms: <https://vercel.com/legal/terms>
- Gemini pricing: <https://ai.google.dev/gemini-api/docs/pricing>
- Gemini rate limits: <https://ai.google.dev/gemini-api/docs/rate-limits>
