# Final Demo Guide — AgentOPS Intelligence

**Date:** 2026-12-15  
**Purpose:** Honest, non-fabricated walkthrough for demo/review. Every stage states whether it is verified, blocked, or requires manual setup.

---

## 1. What can be demonstrated reliably now

| Demo area | Status | What to show |
| --- | --- | --- |
| Backend/frontend app boots | **VERIFIED** | Local backend + frontend; production health endpoints and Vercel root return HTTP 200 |
| Login and RBAC | **VERIFIED locally** | Local seeded accounts; role-gated UI actions and backend enforcement |
| Incidents, logs, services, dashboard, reports, knowledge, audit | **VERIFIED by tests** | Operational modules; use local demo data from `app.seed` |
| AI investigation workflow | **VERIFIED with deterministic/offline paths** | LangGraph investigation stages, checkpoints, evidence, root cause, report generation |
| Code repository and scan queue | **VERIFIED locally** | Create repository, queue scan, run worker `--once` |
| Demo fixture scanning | **VERIFIED locally** | Synthetic demo repository scan produces findings; labeled demo data, never claims real execution |
| Finding redaction | **VERIFIED** | Findings containing credential-like strings are masked |
| Code investigation/patch/approval | **VERIFIED locally** | Investigate finding, propose patch, approve with explicit acknowledgement, block PR if branch not ready |
| GitHub App page | **IMPLEMENTED** | Shows configured/missing settings and installation/repository discovery when credentials exist |
| GitHub webhook code | **FIXED AND TESTED locally** | Signature verification, dedupe, ping processed, installation/push/PR handling covered by code/tests |
| Sandbox scan execution | **BLOCKED** | Show blocked job with explicit reason; never fake a successful scan |
| Production GitHub delivery | **MANUAL VERIFICATION REQUIRED** | Show GitHub delivery response, Render log, and DB row only when captured |

---

## 2. Local demo preparation (no credentials in docs)

1. Start backend and frontend as described in `docs/DEPLOYMENT_GUIDE.md`.
2. Apply migrations and seed local demo data:
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m alembic upgrade head
   .\.venv\Scripts\python.exe -m app.seed
   ```
3. Obtain the local seeded demo account credentials from the local operator/seed configuration; do not paste real production credentials into demo screenshots.
4. Open the frontend, sign in, and verify role-specific navigation.

Local demo flow:

```text
Login
→ Dashboard (summary/trend/breakdowns)
→ Incidents / Logs / Services / Knowledge / Reports / Approvals / Audit
→ Code Intelligence → Repositories
→ Create/select demo repository
→ Queue scan
→ Run scan worker once
→ View scan result and findings
→ Open finding → investigate → patch proposal → approval gate
→ Pull Requests page shows explicit blocked reason if GitHub/branch prerequisites are not met
```

---

## 3. Code Intelligence demo script

### Step A — Repository and scan
- Navigate to **Code → Repositories** and select/create a clearly labeled demo repository.
- Trigger a scan. Queue behavior/dedupe can be shown; job enters `queued`.
- Run worker locally:
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m app.worker.scan_worker --once
  ```
- Expected:
  - Demo fixture scan reaches `succeeded` when demo scans are enabled.
  - Real sandbox-mode scan reaches `blocked` with an explicit reason (for example `sandbox_not_configured`) and produces **no findings**. Do not present this as a security scan.

### Step B — Findings and investigation
- Open a finding produced by the synthetic demo fixture.
- Show findings details, redaction, dedupe/occurrence context, timeline.
- Start an investigation. In offline/local default configuration, show deterministic analysis and `ai_generated=false` honesty marker. If Gemini is configured, do not claim live AI output unless an actual live call is evidenced.

### Step C — Patch and approval
- Propose a patch from the finding.
- Show static validation result; acknowledge that tests were **not executed** when sandbox is unavailable.
- Submit for approval; demonstrate approval/rejection rules and self-approval protection.
- Attempt PR creation without prerequisites; expected: explicit `blocked` reason such as `fix_branch_not_pushed` or `github_not_configured`, never fabricated PR URL.
- Only if an approved patch and ready branch exist and GitHub is configured should PR creation be demonstrated.

### Step D — GitHub App (if credentials/admin available)
- Open **Code → GitHub** as admin.
- Show configured/missing settings (no secret values displayed).
- Show installation `193141957` and linked repository if present.
- Webhook status must be evidenced from GitHub delivery response, Render logs, and `webhook_events`; do not rely on UI alone.

---

## 4. Production verification demo script

1. Show health:
   ```text
   GET https://agentops-intelligence-api.onrender.com/health
   GET https://agentops-intelligence-api.onrender.com/api/v1/health
   GET https://agentops-intelligence-api.onrender.com/api/v1/health/ready
   ```
   Expected: all 200; readiness reports database `ok`, LLM `ok`.

2. Show frontend availability:
   ```text
   GET https://agentops-intelligence.vercel.app/
   ```
   Expected: 200.

3. Warm the Render backend (free plan cold start) before any webhook test.

4. After deploying current local hardening and confirming admin login:
   - Log into production dashboard.
   - Open Code → GitHub; show status/installations/repositories.
   - Redeliver one safe `ping` webhook from GitHub Recent Deliveries.
   - Show GitHub delivery result: HTTP 200, response event `ping`, delivery ID.
   - Show Render log line for `POST /api/v1/code/github/webhook` returning 200.
   - If database access is available, show row:
     ```sql
     SELECT delivery_id, event, action, status, received_at, processed_at, error
     FROM webhook_events
     WHERE delivery_id = '<delivery-id>';
     ```
   - Expected on new code: `event='ping'`, `status='processed'`, `error IS NULL`.

---

## 5. Demo guardrails / honest statements

Say these explicitly during demo:

- "Sandbox execution is not provisioned, so real repository scans are blocked and produce no findings."
- "Demo-fixture scans are synthetic and clearly labeled."
- "AI provider output is deterministic/mock unless live Gemini credentials are actually exercised and evidenced."
- "Production admin credentials are not yet verified; dashboard access requires valid login or password reset."
- "Actual signed GitHub webhook delivery is not verified until the GitHub response, Render log, and `webhook_events` row are shown."
- "Render free instance can sleep; GitHub webhook timeouts can occur during cold start."
- "The production service does not currently include a background worker, so queued scans require separate worker provisioning."
- "Organizations/invitations are API-only; there is no dedicated admin UI yet."

---

## 6. Do not do during demo

- Do not display secrets, environment values, tokens, private keys, or production admin passwords.
- Do not create/delete real repositories or installations.
- Do not force-push or merge production PRs.
- Do not enable sandbox execution without a verified isolated runner.
- Do not trigger repeated webhook deliveries.
- Do not modify production data or settings without authorization.
