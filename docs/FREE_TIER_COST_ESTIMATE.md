# Free-Tier Cost Estimate and Architecture Comparison

**Research / access date:** 2026-12-15  
**Currency:** USD, monthly estimates assuming current free tiers and no paid add-ons.  
**Scope:** Cost/feasibility analysis for AgentOPS Intelligence under a zero-budget constraint. Not a billing guarantee; provider limits and terms change.  
**Related:** `docs/GITHUB_ACTIONS_FEASIBILITY.md`, `docs/GITHUB_ACTIONS_SECURITY_REVIEW.md`, `docs/PHASE_2_VERIFICATION_REPORT.md`

## 1. Current deployment baseline (as described by the project)

| Component | Current service | Plan | Cash cost (within free limits) |
| --- | --- | --- | --- |
| Frontend | Vercel | Hobby (free) | `$0` |
| Backend API | Render | Free web service | `$0` |
| Database | Existing configured PostgreSQL service | Unknown provider/plan — **assumption flag** | `$0` if free tier; otherwise `$0` unverified |
| LLM | Google Gemini API | Free tier (model `gemini-3.8-flash` in default config) | `$0` within free tier |
| GitHub App | Existing GitHub App integration | No paid GitHub plan required for existing webhooks/REST | `$0` |
| Background worker | Not deployed in checked-in Render blueprint | None | N/A |
| Sandbox runner | Not deployed; execution disabled | None | N/A |

> **Database assumption:** The project states it uses an existing configured PostgreSQL service. The provider's exact free-tier terms were not verified in this audit. Render Free Postgres limits are listed below as a reference (1 GB, expires 30 days after creation, 14-day grace, no backups), but they apply only if the database is actually Render Free Postgres. Confirm provider, expiry, storage, connection limits, and backup policy before relying on it.

## 2. Verified free-tier facts (official sources, accessed 2026-12-15)

### 2.1 GitHub Free / GitHub Actions

Sources:  
- <https://docs.github.com/en/billing/concepts/product-billing/github-actions>  
- <https://docs.github.com/en/actions/reference/limits>

- GitHub Free includes `$12 USD/month` of Actions compute.
- Standard Linux 2-core runner rate: `$0.006/minute` (≈ 2,000 included minutes/month); Linux 1-core `$0.002/min`; Linux 2-core ARM `$0.005/min`; Windows `$0.010/min`; macOS `$0.062/min`.
- Public repositories: standard GitHub-hosted runners are free of charge.
- Private/internal repositories: standard runners and storage draw from included quota. Without a payment method, usage is blocked once included quota is consumed.
- Artifact storage included: `500 MB` (shared with GitHub Packages). Overage: `$0.25/GB-month`. Cache storage included: `10 GB` per repository; overage `$0.07/GB-month`.
- Selected limits: workflow run max 35 days; GitHub-hosted job max 6 hours; Free plan up to 20 concurrent standard jobs (macOS max 5); 50 re-runs; workflow file max 500 KB; 100 pending runs per concurrency group with `queue: max`; `GITHUB_TOKEN` 1,000 requests/hour/repo; GitHub App installation rate limit starts at 5,000 requests/hour and scales with repos/users.
- No payment method on file means no overage spend; jobs stop when included compute is exhausted.

### 2.2 Render Free

Source: <https://render.com/docs/free>

- Free web services, Render Postgres, Key Value, and static sites exist; Render states free services are not for production.
- `750` free instance hours per workspace per calendar month (no rollover); if exhausted, free services are suspended until the next month.
- Free web service spins down after `15 minutes` without inbound traffic (HTTP/WebSocket); spin-up takes about `1 minute`.
- Free compute: `0.1 CPU` / `512 MB` RAM; single instance; can be restarted at any time.
- Ephemeral filesystem: data is lost on redeploy, restart, or spin-down; no persistent disks.
- No inbound private-network traffic to free web services; blocks SMTP ports 25/465/587; reserved ports; no scaling beyond one instance; no one-off jobs; no shell.
- Free background workers are **not** listed among free service types — a continuously running worker is a paid capability.
- Service-initiated traffic thresholds can suspend free services that call external DB/API/storage heavily.
- Free Postgres reference: one active per workspace, `1 GB` fixed, expires `30 days` after creation, `14-day` grace then deleted, no backups, no managed pooling; restarts during maintenance.
- Bandwidth/build-pipeline included amounts are shown in the dashboard; overage may be billed or service suspended/disabled without payment.

### 2.3 Vercel Hobby

Sources:  
- <https://vercel.com/docs/plans/hobby>  
- <https://vercel.com/docs/limits/fair-use-guidelines>  
- <https://vercel.com/legal/terms>

- Hobby included limits (as listed, page updated 2026-11-12): 50,000 Global Config Reads; 250 Global Config Writes; 100 GB Fast Data Transfer; 10 GB Fast Origin Transfer; 1,000,000 CDN Requests; 4 CPU-hours Active CPU; 360 GB-hours Provisioned Memory; 1,000,000 Function Invocations; 5,000 Image Transformations; 300,000 Image Cache Reads; 100,000 Image Cache Writes; Speed Insights 10,000 events/30 days; Web Analytics 50,000 events/month; Workflow Events 50,000/month; 1 GB Workflow Data Written; 500 Connect Token Requests; 1,000 Connect Triggers.
- Hobby has no billing cycle; when usage limits are exceeded, projects are typically paused until the next 30-day window (Web Analytics may resume after 7 days). Fair-use guidelines state Hobby projects can be paused when exceeding included usage.
- Hobby limits include max function duration 300 s, build 2 vCPU / 8 GB memory / 64 GB disk, 100 deployments/day, 200 projects, 1-hour runtime logs, 10 WAF IP-blocking rules, 3 custom rules.
- **Terms issue (verified in Vercel Terms, accessed 2026-12-15):** Hobby is limited to personal, non-commercial use; Vercel may disable/remove Hobby projects/deployments with or without notice; Hobby/trial Content may be used to train AI/ML models and shared with third parties. This is a material risk for a commercial AgentOPS product or sensitive demo data.

### 2.4 Gemini API

Sources:  
- <https://ai.google.dev/gemini-api/docs/pricing>  
- <https://ai.google.dev/gemini-api/docs/rate-limits>

- Free tier availability and limits vary by model and project; free-tier content may be used to improve Google products. Rate limits are enforced per project (not per API key) with RPM/TPM/RPD; daily reset at midnight Pacific. The fetched rate-limit page did not enumerate fixed free-tier RPM/RPD numbers for the default `gemini-3.8-flash` model; check Google AI Studio for the project's current limits. Do not assume unlimited free usage.
- `gemini-3.8-flash` per official pricing page (accessed 2026-12-15):
  - Standard free tier: input/output free of charge (limited access; data used to improve products).
  - Paid standard tier: input `$0.75 / 1M tokens` through 2026-12-31, `$1.50 / 1M` from 2027-01-01; output `$3.75 / 1M` through 2026-12-31, `$7.50 / 1M` from 2027-01-01; context caching `$0.075` → `$0.15 / 1M`.
  - Grounding with Google Search and Batch API are not available on free tier for this model; Batch paid is half of standard rates.
- **Local cost-estimator limitation (verified in code):** `backend/app/llm/client.py` `_PRICES` contains `gemini-2.0-flash`, `gemini-1.5-flash`, and several OpenAI models, but **not** the default config model `gemini-3.8-flash`. `estimate_cost()` returns `0.0` for unknown models, so AgentOPS `estimated_cost_usd` currently records `$0.00` for the default Gemini model even on a paid tier. Tests use `gemini-2.0-flash`. This does not change the free-tier cash cost (`$0`), but it means internal cost dashboards under-report if the project later switches to paid Gemini unless `_PRICES` is updated. This audit did not change code (out of scope for `_refresh_usage` fix).

## 3. Cost comparison by architecture

All figures assume usage inside free limits. Any overage triggers either blocks or requires a paid plan/payment method.

| Architecture | Frontend | Backend | Database | LLM | GitHub Actions | Cash total / month | Realistic free-tier ceiling |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **1. Current architecture without GitHub Actions** (webhook → backend → queued/blocked job) | Vercel Hobby `$0` (non-commercial terms) | Render Free `$0` (750 h, cold start) | Existing PostgreSQL `$0` if free tier (verify) | Gemini free tier `$0` (limits/data-use) | None (`$0`) | **`$0`** | Demo/light usage; no worker/sandbox execution; Render sleep; DB free-tier expiry risk; Vercel Hobby non-commercial |
| **2. Current architecture with GitHub Actions** (A or B style without Gemini orchestration) | `$0` | `$0` | `$0` (assumption) | `$0` or N/A | `$0` within `$12` compute (~2,000 Linux 2-core min) + `500 MB` artifacts; public repo standard runners free | **`$0`** | Limited by Actions minutes/storage for private repos; callback endpoints not implemented; cold start/timeout issues; no continuous worker |
| **3. GitHub Actions + AgentOPS backend + Gemini** (Architecture C) | `$0` | `$0` (Render Free; no background worker) | `$0` (assumption) | `$0` within Gemini free limits | `$0` within GitHub Free quota (public repos free standard runners) | **`$0`** | Best demo candidate: public repo static analysis + OIDC callback + synthetic/free-tier Gemini explanations; limited quotas and no production SLA |
| **4. Future hybrid (reference only, not recommended now)** | Vercel Pro / paid | Paid Render web + background worker | Paid managed Postgres with backups | Paid Gemini tier | Paid Actions minutes/larger runners if needed | `$20+`/month + usage (not researched for exact current prices) | Production reliability, always-on worker, commercial terms, higher quotas, backup/SLA |

**Monthly cost estimate:** For Architectures 1–3, the expected cash cost is **`$0/month`** only while every service stays inside its free limits and terms. Architecture 4 is explicitly out of current budget and not recommended as an immediate step.

```mermaid
flowchart LR
    subgraph Free["$0 within limits (free but limited)"]
        V[Vercel Hobby: frontend]
        R[Render Free: FastAPI web]
        DB[(Existing PostgreSQL free tier - verify)]
        G[Gemini free tier]
        GA[GitHub Free: Actions ~2,000 Linux 2-core min + 500 MB artifacts]
    end
    subgraph Paid["Requires budget (postpone)"]
        W[Always-on worker]
        SR[Dedicated secure sandbox runner]
        PDB[Managed Postgres backups/HA]
        VP[Vercel Pro commercial]
        PG[Paid Gemini / Actions overage]
    end
    Free -.->|quota exhaustion or production need| Paid
```

## 4. Free-tier limitations and operational implications

### 4.1 Cold starts

- Render Free spins down after 15 minutes without inbound traffic and takes ~1 minute to spin up. First GitHub webhook/callback/API request after idle will be slow; GitHub webhook delivery timeouts and workflow callback timeouts can occur.
- GitHub redelivers failed webhook deliveries; AgentOPS webhook delivery dedupe handles duplicates, but callback endpoints (not implemented) would need idempotent retry handling.
- Vercel Functions Hobby max duration 300 s (if used); frontend static hosting has no cold start.

### 4.2 Build and scan limitations

- GitHub Actions free compute is `$12/month` (~2,000 Linux 2-core minutes). Private repository Jobs count against it; public repository standard runners are free. Artifacts are limited to 500 MB included; heavy repositories/scans can exhaust quota quickly.
- GitHub-hosted jobs are capped at 6 hours each; workflow runs at 35 days max; concurrency on Free is 20 standard jobs (5 macOS) and 100 pending per concurrency group with `queue: max`.
- No real scan executes in AgentOPS today: sandbox runner is not deployed and execution is disabled. GitHub Actions static analysis would be a separate lightweight pipeline, not the existing sandbox scan path.
- Render Free compute 0.1 CPU/512 MB cannot run heavy analysis/LLM orchestration concurrently with API traffic.

### 4.3 Database limitations

- Verify the existing PostgreSQL provider. If Render Free Postgres: 1 GB storage, expires 30 days after creation (14-day grace then deletion), no backups, no managed pooling, maintenance restarts.
- Render Free web services have ephemeral filesystems and no persistent disks; SQLite is not durable on Render Free. Do not rely on local `agentops.db` in production.
- Free databases may have connection limits; Render Free can restart; long-running investigations/LLM calls should be resilient to restarts (checkpoints exist for incident workflows, but external callback ingestion should be idempotent).

### 4.4 LLM cost considerations

- Gemini free tier is `$0` but rate-limited per project and free-tier data may be used to improve Google products; do not use it for private/sensitive code without explicit approval.
- AgentOPS default model `gemini-3.8-flash` is not in `_PRICES`, so recorded `estimated_cost_usd` is always `$0.00` for that model. If the project moves to paid Gemini, update `_PRICES` and add budget alerts; paid prices as of 2026-12-15 are `$0.75/$3.75 per 1M` input/output through 2026-12-31, doubling from 2027-01-01.
- Control token usage with prompt/context bounds, per-run limits, and usage recording (`LLMUsageRecord`); live production Gemini has not been executed or cost-measured in this audit.

### 4.5 GitHub App / API limits

- Existing webhook and installation token usage is free within GitHub App rate limits (minimum 5,000 requests/hour scaling with repos/users; `GITHUB_TOKEN` 1,000 req/hour/repo).
- No GitHub App permission, secret, or webhook change was made in this audit.

## 5. What can be demonstrated without spending money

1. **Local/offline demo (most reliable):** full test suites and mock integrations (309 backend passed / 1 skipped; 36 frontend tests; production frontend build) with synthetic data; no network dependency.
2. **Public repository static-analysis demo (free, if implemented later):** a workflow on a public demo repo using standard free runners → OIDC-signed findings callback to Render Free backend → Gemini free-tier explanation for a synthetic/demo finding; keep prompts tiny, accept cold-start delay (wake backend before demo), and show honest scan/workflow status.
3. **Existing GitHub integration demo:** repository connect/discover/sync/disconnect, webhook install/push handling, queued/blocked scan job behavior without claiming a scan executed; organization-scoped isolation.
4. **Incident/AI workflow demo:** mocked Gemini or a small number of live free-tier Gemini calls with synthetic incidents; pause/approve/resume flow and usage records.
5. **Patch/PR lifecycle demo:** explain recommended → validated (partial without sandbox) → approved → external pushed branch → opened PR (tested with fake GitHub client only; no live PR claimed).

**Cannot be honestly demonstrated without paid/dedicated infrastructure:** real repository clone + arbitrary code execution in a secure sandbox, always-on background worker processing queued scans, reliable long-running scans/investigations, production SLA/backups, live end-to-end GitHub PR creation with real remediation branch, or private-repo heavy scanning beyond tiny free quotas.

## 6. Assumptions and verification gaps

- Assumes Render Free web service, Vercel Hobby, GitHub Free, and Gemini free tier remain available with current limits; providers may change terms. Re-check official pages before relying on any number.
- Existing PostgreSQL provider/plan is unverified; if it is a paid plan, cash cost is not `$0`.
- GitHub Actions usage estimates use the official example rate `$0.006/min` for standard Linux 2-core; exact included minutes depend on runner type and account billing details.
- Gemini free-tier RPM/RPD/TPM for `gemini-3.8-flash` were not published as fixed numbers on the fetched rate-limit page; check AI Studio per project. No live Gemini request was made.
- No paid plan prices were researched for the "future hybrid" row; it is a directional reference only.

## 7. Recommendation

Stay on **Architecture 1 now** (`$0`, already implemented) and, if a GitHub Actions demo is desired, prototype **Architecture 3 (C)** only for a public demo repository within free quotas after implementing OIDC/callback validation and untrusted-input handling. Do **not** adopt paid infrastructure as the immediate next step. Address free-tier risks first: verify the PostgreSQL provider/expiry/backups, respect Vercel Hobby's non-commercial and AI-training terms (avoid commercial/sensitive data there), keep Render in mind for cold starts/spin-down, and treat Gemini free-tier data-use/rate limits as demo-only constraints.

## 8. Sources (accessed 2026-12-15)

- GitHub Actions billing: <https://docs.github.com/en/billing/concepts/product-billing/github-actions>
- GitHub Actions limits: <https://docs.github.com/en/actions/reference/limits>
- GitHub Actions events: <https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows>
- Render Free: <https://render.com/docs/free>
- Vercel Hobby: <https://vercel.com/docs/plans/hobby>
- Vercel fair use: <https://vercel.com/docs/limits/fair-use-guidelines>
- Vercel Terms: <https://vercel.com/legal/terms>
- Gemini pricing: <https://ai.google.dev/gemini-api/docs/pricing>
- Gemini rate limits: <https://ai.google.dev/gemini-api/docs/rate-limits>
