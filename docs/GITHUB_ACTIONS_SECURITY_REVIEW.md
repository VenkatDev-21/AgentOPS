# GitHub Actions Security Review for AgentOPS Intelligence

**Research / access date:** 2026-12-15  
**Scope:** Threat model, security requirements, and review of proposed GitHub Actions architectures A, B, and C.  
**State:** Design review only. No workflow file exists under `.github/workflows`; no workflow, secret, permission, or webhook was created or changed.  
**Related:** `docs/GITHUB_ACTIONS_FEASIBILITY.md`, `docs/FREE_TIER_COST_ESTIMATE.md`, `docs/PHASE_2_VERIFICATION_REPORT.md`

## 1. Security rules applied

1. Never execute untrusted pull request code with privileged secrets or write tokens.
2. Never use `pull_request_target` to check out or execute untrusted pull request code.
3. Use least-privilege `permissions` on workflows and jobs.
4. Pin third-party Actions to full-length commit SHAs (verified from the upstream action repository, not a fork).
5. Treat workflow artifacts and callback payloads as untrusted input.
6. Validate repository ID, installation ID, organization ownership, workflow run ID, run attempt, and commit SHA on the backend.
7. Prevent replay attacks and duplicate callbacks (nonce/JTI tracking, timestamp/signature checks, idempotency keys, webhook delivery dedupe).
8. Do not treat a successful workflow run as proof that a scan was secure, complete, or free of false negatives.
9. Do not claim GitHub-hosted runners are a complete sandbox for arbitrary untrusted code.
10. Do not expose AgentOPS backend secrets (Gemini API key, GitHub App private key, webhook secret, database URL, Render env vars) to repository workflows.

## 2. Trust boundaries and data flow

```mermaid
flowchart TB
    subgraph Untrusted[Untrusted zone]
        PR[Fork / contributor PR code and workflows]
        REPO[Scanned repository workflow files]
        ART[Workflow artifacts and callback payloads]
    end
    subgraph Semi[GitHub-controlled]
        GHA[GitHub-hosted runner]
        GHAPI[GitHub REST API / OIDC issuer]
    end
    subgraph Trusted[AgentOPS trusted zone]
        API[FastAPI backend]
        DB[(PostgreSQL)]
        LLM[Gemini API]
    end

    PR --> REPO
    REPO --> GHA
    GHA --> ART
    ART -->|OIDC JWT or HMAC + JSON claims| API
    API -->|Validate identity, org, run, sha, dedupe| DB
    API -->|Bounded prompts, sanitized findings| LLM
    API -->|Installation token, least scope| GHAPI
```

**Key trust rule:** repository workflows, artifacts, and callbacks are outside AgentOPS's trust boundary. Only the backend, its database, and server-side secrets are trusted. The GitHub API and OIDC issuer are trusted only for identity/signature verification; claims must still be checked against local state (repository, installation, organization, active status).

## 3. Threat model and required controls

| Threat | Affected architectures | Required control | Status in AgentOPS |
| --- | --- | --- | --- |
| Fork PR / untrusted code runs with backend secrets | A/B/C | Use `pull_request` with read-only token and no secrets; never `pull_request_target` + PR checkout; never pass AgentOPS secrets; require maintainer approval for first-time fork contributors | Existing app does not run repo code; no workflows exist. Future workflow must follow this. |
| Malicious workflow change in scanned repo | B/C | Workflows in untrusted repos are untrusted; prefer AgentOPS-owned/static workflow template and treat results as advisory; do not grant AgentOPS secrets to repo; validate workflow identity/ref/sha; pin third-party actions to SHA | NOT IMPLEMENTED (no workflow); design requirement |
| Callback forgery (fake "scan complete" payload) | A/B/C | Authenticate callbacks with GitHub OIDC JWT signature/issuer/audience or HMAC; never trust payload alone; reject unauthenticated requests | NOT IMPLEMENTED |
| Replay / duplicate callbacks | A/B/C | Track OIDC `jti` or signature nonce with TTL; dedupe by `(repo_id, run_id, run_attempt, sha, payload_hash)`; webhook delivery dedupe already exists for GitHub webhooks | Webhook delivery dedupe VERIFIED; callback replay protection NOT IMPLEMENTED |
| Cross-org / cross-repo result injection | A/B/C | Backend resolves `repository_id` and `installation_id` to local rows and verifies owning `organization_id`, installation status (`active`), and scan enablement; reject mismatches | Org-scoped mapping and inactive-install rejection VERIFIED for existing webhook/discovery paths; callback path NOT IMPLEMENTED |
| Token over-privilege (`GITHUB_TOKEN` or App token) | A/B/C | Workflows set explicit `permissions` (`contents: read` default, `id-token: write` only where needed); App permissions remain minimal (no `Actions: write` unless dispatch is actually adopted; no `Workflows: write`) | Existing integration does not modify permissions; design requirement |
| Untrusted artifact / file parsing | A/B/C | Do not execute downloaded artifacts; enforce size/type limits; validate JSON schema; sanitize strings; avoid path traversal and archive bombs | NOT IMPLEMENTED |
| Prompt injection from repository content into Gemini | C | Treat findings/code snippets as untrusted; bound snippet length; delimit and label untrusted data; never let model call tools or reveal secrets; log usage | Existing LLM client has fixed endpoint and server-side key; GitHub Actions findings ingestion and prompt hardening NOT IMPLEMENTED |
| Secret leakage in workflow logs | B/C | No backend secrets in workflow; use OIDC; mask values; never echo tokens/payloads; least-privilege ephemeral tokens | NOT IMPLEMENTED (no workflow) |
| Actions quota exhaustion / denial of service | A/B/C | Per-repo concurrency groups, timeouts, path filters, approval for forks, backend rate limits, callback size limits | NOT IMPLEMENTED |
| Supply-chain compromise via movable tag | A/B/C | Pin third-party Actions to full commit SHA from upstream; review action source; Dependabot updates | NOT IMPLEMENTED (no workflow) |
| Private repository credential exposure to runner | A/B/C | Do not hand long-lived clone tokens to untrusted containers; short-lived scoped tokens, read-only, network isolation; dedicated secure runner for arbitrary code | NOT IMPLEMENTED; blocked on secure runner design |
| `workflow_run` privilege escalation (artifact from untrusted workflow) | B/C | Do not download/execute untrusted artifacts in privileged `workflow_run`; treat as data only | NOT IMPLEMENTED |

## 4. Architecture-specific security assessment

### 4.1 Architecture A — AgentOPS dispatches workflow via GitHub API

- **Strengths:** AgentOPS controls when a workflow is triggered; installation token is server-side; no backend secrets go to GitHub.
- **Required App permission:** `Actions: write` (workflow dispatch) or `Contents: write` (repository dispatch). This is broader than the current integration's needs; grant only if Architecture A is adopted, and prefer the narrowest endpoint.
- **Risks:**
  - The workflow file on the target repository's default branch is repository-controlled and may be modified by repo maintainers; dispatch can run an untrusted workflow. Do not treat its output as trusted.
  - Callback from workflow to AgentOPS still needs OIDC/HMAC and replay protection.
  - Polling workflow runs/artifacts requires `Actions: read`-capable token and treating artifacts as untrusted.
  - Dispatch input payloads are visible in GitHub UI/logs; do not include secrets or sensitive data.
- **Verdict:** Feasible with existing GitHub App only after adding `Actions: write`; not recommended as first step because it requires broader App permission and still needs repository workflow presence. Free-tier limited (compute/storage).

### 4.2 Architecture B — GitHub Actions receives repository events and sends results to AgentOPS

- **Strengths:** Doesn't require AgentOPS to trigger workflows; uses repository's own `GITHUB_TOKEN` and events; fits GitHub-native CI.
- **Risks:**
  - Repositories must install/commit the workflow; AgentOPS cannot assume a trusted workflow exists. A malicious repository can forge any payload it wants (even with a valid OIDC token from its own workflow). Backend must not treat "valid OIDC" as "trusted scan result"; it only authenticates the repository/run identity, then applies validation and marks findings as untrusted external input.
  - Fork PRs must run with read-only tokens and no secrets; `pull_request_target` must not execute PR code.
  - Callback endpoint is publicly reachable (Render) — needs authentication, rate limiting, size limits, and replay protection.
  - Render Free cold start can cause callback timeouts; retries must be idempotent.
- **Verdict:** Feasible for public repos/demo with OIDC + strict validation; limited for private repos by Actions minutes/storage; not a replacement for a secure sandbox runner.

### 4.3 Architecture C — Actions static analysis → AgentOPS → Gemini

- **Strengths:** Backend remains the only holder of Gemini and GitHub App secrets; static analysis is deterministic and can run with read-only `contents: read`; OIDC callback authenticates workflow identity; Gemini explains findings without executing code.
- **Risks:**
  - Static analysis tools/actions are supply-chain dependencies; pin to full commit SHA and review.
  - Findings may include malicious strings (prompt injection, log injection, path traversal in artifact names); sanitize and bound before DB and Gemini.
  - False sense of security: a successful workflow or empty finding set does not prove absence of vulnerabilities; UI/API must label scan coverage and workflow status honestly.
  - Gemini free tier may use data to improve products; do not send real private repository code/sensitive data without approval/paid terms.
  - Render Free has no always-on worker; synchronous Gemini calls in a callback might exceed request timeouts/cold start; design async/queued processing in DB and bounded timeouts.
- **Verdict:** Safest and most practical zero-budget architecture for a public-repo demo; requires callback/OIDC implementation and untrusted-input handling that do not exist yet.

## 5. Backend validation contract (required for any callback implementation)

For every callback, the backend must verify all of the following before storing findings or invoking Gemini:

1. **Authentication:** valid GitHub OIDC JWT (signature via GitHub JWKS, `iss=https://token.actions.githubusercontent.com`, expected `aud`) OR valid HMAC signature with rotated secret and timestamp window. No unauthenticated callbacks.
2. **Repository identity:** `repository_id` matches an existing internal repository row for the claimed repository; not disconnected/archived; `scan_enabled` true if scanning is expected.
3. **Installation identity:** installation exists, status is `active` (reject `suspended`/`revoked`), belongs to the same organization as the repository.
4. **Organization ownership:** derived from the installation/repository rows, never trusted from payload; cross-org attempts return 403/404 without leaking existence.
5. **Workflow run identity:** `run_id`, `run_attempt`, `workflow_ref`/`workflow_sha`, `event_name`, `ref`, and `sha` are recorded; reject unknown/duplicate writes; ensure run belongs to repository.
6. **Commit SHA:** matches the pushed commit/PR head or merge SHA recorded for the scan job; reject stale/mismatched SHA or cross-repo SHA.
7. **Replay / duplicate protection:** OIDC `jti` (or HMAC nonce) stored with TTL; idempotency key prevents duplicate finding ingestion; conflicting payload for same key rejected/quarantined.
8. **Payload validation:** schema validation, maximum size (e.g., bounded JSON, max findings), string sanitization, reject unexpected fields, no execution of artifact content.
9. **Audit:** record callback accepted/rejected, reason, actor/run identity, organization, repository, SHA, and resulting scan status. Existing audit patterns (`AuditEvent`, repository events) can be reused.
10. **Honest status:** workflow success ≠ scan success; distinguish workflow completion, ingestion, analysis, and finding states. Do not mark scan `succeeded` solely because workflow run succeeded.

## 6. Pinning, permissions, and workflow hardening checklist (for a future approved change)

- [ ] Workflow uses `permissions: contents: read` at top level; `id-token: write` only on the job/step that obtains OIDC token.
- [ ] Third-party Actions pinned to full-length commit SHAs; no `@main`/`@v1`.
- [ ] No backend secrets in repository workflow or environment; no `secrets.*` passed to PR code.
- [ ] `pull_request` (not `pull_request_target`) used for PR validation; no privileged `workflow_run` checkout of untrusted code.
- [ ] `concurrency` group per repository/ref to avoid duplicate runs; no `queue: max` + `cancel-in-progress` combination.
- [ ] `timeout-minutes` set on jobs; minimal checkout depth/permissions; avoid `persist-credentials: true` if only reading.
- [ ] Artifacts treated as untrusted; size limits; no `download-artifact` execution in privileged workflows.
- [ ] Callback payload signed/OIDC-authenticated; backend validates repo/installation/org/run/sha; replay protection; rate limiting.
- [ ] No secrets printed; GitHub secret masking enabled; logs sanitized.
- [ ] Workflow files changed via reviewed PRs with CODEOWNERS protection; branch protection enabled for default branch.
- [ ] Dependabot/Actions updates monitored; SHA pins updated deliberately.

## 7. Findings summary

| Finding | Status |
| --- | --- |
| Existing webhook HMAC verification, delivery dedupe, signed one-time install state | VERIFIED (Phase 2 code/tests) |
| Existing organization-scoped repository/installation mapping and inactive-install rejection | VERIFIED (Phase 2 code/tests) |
| No `.github/workflows` exists and no workflow was created/triggered | VERIFIED |
| No GitHub Actions dispatch or callback endpoint implemented | NOT IMPLEMENTED |
| OIDC callback verification, replay protection, findings ingestion, untrusted-input handling | NOT IMPLEMENTED |
| GitHub-hosted runner limitation documented (not a complete sandbox for arbitrary code) | VERIFIED (documented) |
| `pull_request_target` misuse risk documented and prohibited | VERIFIED (documented) |
| SHA pinning / least-privilege permission requirements documented | VERIFIED (documented) |
| Private repository secure clone credential path for runners | BLOCKED (requires secure runner design, not in scope) |
| Live GitHub Actions / Gemini / PR end-to-end security test | NOT TESTED (no workflow, no live run) |
| Production secrets exposed to workflows | VERIFIED NOT DONE (no workflow/secrets changed) |

## 8. Residual risks and explicit non-claims

- A workflow run succeeding does not prove that the scan was complete, accurate, or secure; coverage, tool versions, and rules must be recorded and presented honestly.
- GitHub-hosted runners are isolated ephemeral VMs, but they are not a certified secure sandbox for arbitrary untrusted code, and running untrusted build/test code there can still abuse network/credentials available to the job.
- Static analysis inside a repository-controlled workflow can be modified or disabled by repository maintainers; results are advisory unless workflow integrity is enforced externally.
- This review did not run any GitHub Actions workflow, did not perform penetration testing, and did not test OIDC/callback code (none exists).
- Free-tier services (Render Free, Vercel Hobby, Gemini free tier, GitHub Free) can change limits/terms; re-verify before relying on them for production or commercial use.

## 9. Official sources (accessed 2026-12-15)

- Secure use reference: <https://docs.github.com/en/actions/reference/security/secure-use>
- Securely using `pull_request_target`: <https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target>
- `GITHUB_TOKEN`: <https://docs.github.com/en/actions/concepts/security/github_token>
- GitHub-hosted runners: <https://docs.github.com/en/actions/concepts/runners/github-hosted-runners>
- OIDC: <https://docs.github.com/en/actions/concepts/security/openid-connect>
- Workflow artifacts: <https://docs.github.com/en/actions/concepts/workflows-and-actions/workflow-artifacts>
- Events that trigger workflows: <https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows>
- Approve runs from forks: <https://docs.github.com/en/actions/how-tos/manage-workflow-runs/approve-runs-from-forks>
- Concurrency: <https://docs.github.com/actions/how-tos/writing-workflows/choosing-when-your-workflow-runs/control-the-concurrency-of-workflows-and-jobs>
- GitHub Actions billing: <https://docs.github.com/en/billing/concepts/product-billing/github-actions>
- GitHub Actions limits: <https://docs.github.com/en/actions/reference/limits>
- GitHub App permissions: <https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps>
- Choosing GitHub App permissions: <https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app>
- Render Free: <https://render.com/docs/free>
- Vercel Terms: <https://vercel.com/legal/terms>
- Gemini pricing: <https://ai.google.dev/gemini-api/docs/pricing>
- Gemini rate limits: <https://ai.google.dev/gemini-api/docs/rate-limits>
