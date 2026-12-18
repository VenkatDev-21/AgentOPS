# Security model

This document is the security contract for the AgentOPS application and deployment
troubleshooting product as implemented and tested in this build. It favors
"refuse until proven safe" over "trust until proven malicious".

---

## 1. Identity and sessions

- Passwords are hashed with **Argon2id** (pwdlib); a server-side password policy is
  enforced on registration and change.
- Sessions are **bearer JWTs (HS256)** carrying a `token_version` claim. Logout bumps the
  version, revoking every previously issued token even if still cryptographically valid.
- Login is rate-limited (`AUTH_RATE_LIMIT_PER_MINUTE`) and locked out after
  `LOGIN_MAX_FAILED_ATTEMPTS` failures for `LOGIN_LOCKOUT_MINUTES`.
- The app refuses to start in production with the default `SECRET_KEY`, `DEBUG=true` or a
  SQLite database (`validate_runtime()`).

## 2. Authorization (RBAC)

Roles: `admin`, `engineer` (displayed as Developer in the UI). Enforcement is server-side via FastAPI
dependencies; the UI only mirrors it.

| Rule | Enforcement |
| --- | --- |
| Read/list endpoints (code and operations) | any authenticated user (`CurrentUser`) |
| Mutations on scans, findings, comments, investigations, patches, PRs | `OperatorUser` (admin or engineer) |
| Repository registration/disconnect, GitHub App management, code settings | `AdminUser` |
| Role administration, audit trail | admin only, with a last-admin guard on role changes |

Code Intelligence matrix (verified against the endpoints):

| Action | Minimum role |
| --- | --- |
| View repositories, scans, findings, patches, PRs, investigations, audit modules | any authenticated user |
| Trigger/cancel scans, update findings, comment, investigate, create/validate/decide patches, request PRs | engineer |
| Register or disconnect repositories, connect/revoke GitHub installations, sync repositories, view code settings, manage users and invites | admin |

## 3. Tenant isolation

Every business record carries `organization_id` and every query filters on it. A
cross-tenant probe — by id, by fingerprint, by installation — returns **404, not 403**, so
an attacker cannot even confirm that an identifier exists in another organization. This is
tested explicitly for the Code Intelligence resources (including the investigations list
added in this phase).

## 4. Untrusted repository content

| Vector | Control |
| --- | --- |
| Arbitrary code execution via scanning | No repository code is ever executed on the API host or in the worker. Real scanning requires a provisioned sandbox runner; until then sandbox scans are recorded `blocked` with a reason (`docs/SANDBOX_SECURITY.md`). |
| Prompt injection via repo text / findings | Evidence and repository content are passed to agents as delimited, untrusted data with an explicit instruction hierarchy; agent output must satisfy strict schemas before it can influence anything. |
| AI findings treated as truth | Investigations are labelled: provider, model, `ai_generated` flag, confidence, evidence references. The default provider is deterministic (`mock`), and the UI says "Deterministic investigations only" rather than implying a model was consulted. |
| Malicious patch content | Patches are diff text with static validation only in this build; validation status is visible per patch, and approving a patch without executed tests requires an explicit "tests were not executed here" acknowledgement that is stored with the decision. |
| Auto-merge / auto-deploy | Not implemented, by design. PRs are only created for approved patches, never merged by AgentOps; no deployment action exists for code. |

## 5. GitHub integration

- **App, not PAT.** Repository access uses installation tokens minted server-side per
  request from an RS256 App JWT. Tokens are never persisted, logged or exposed to the
  browser.
- **Live verification before storage.** An installation record is only created after
  `GET /installations/{id}` succeeds with the App credentials; a callback redirect alone
  is never trusted.
- **Signed install state.** The install link carries a short-lived JWT bound to the
  acting user and organization, and the JWT names a server-side `github_install_states`
  row that is burned the first time the callback decodes it — a captured state value
  cannot be replayed, and minting a new state revokes the previous pending one.
- **No cross-organization hijack.** An installation that another organization already
  claims is refused before any GitHub call, so an admin cannot attach someone else's
  installation by guessing its id (audit finding F2). Every connect and revoke is audited.
- **Webhook authenticity.** `X-Hub-Signature-256` is verified with HMAC-SHA256 over the
  raw body against `GITHUB_WEBHOOK_SECRET`; unsigned or forged deliveries are rejected.
- **Replay protection.** `X-GitHub-Delivery` is required and unique; duplicates are
  recorded as `duplicate` without reprocessing. Every delivery is stored with its
  outcome (`received → processed | ignored | failed | duplicate`).
- **Least privilege.** The App requests Contents (read/write), Metadata (read-only) and
  Pull requests (read/write) — no administration, no secrets reading, no org-wide
  permissions.

## 6. Platform hardening

- **Uploads** — extension, MIME and size validated; parsed in memory; raw files are not
  kept on disk. Log lines are redacted (emails, tokens, keys, IPs) before storage.
- **SSRF** — real health checks only reach hosts on `HEALTH_CHECK_ALLOWLIST`; redirects
  are refused; unconfigured endpoints are marked simulated, never probed.
- **CORS** — strict allow-list from configuration.
- **Response hygiene** — request IDs on every response and in every error; security
  headers and a locked-down CSP on `/api/*`; `Strict-Transport-Security` is added when
  `APP_ENV=production` (managed platforms terminate TLS at their edge); one uniform
  error envelope
  (`code`, `message`, `details`, `request_id`) that never leaks stack traces.
- **Rate limiting** — login uses two windows: a strict per-IP+account window that stops
  brute force against one account, and a much higher per-IP window so an office behind a
  shared NAT is not locked out collectively. Registration and other auth endpoints are
  limited too. Counters live in-process by default; set `RATE_LIMIT_BACKEND=redis` with
  `REDIS_URL` to share them across workers and instances (if Redis is unreachable the
  limiter fails open and logs a warning rather than locking everyone out). Account
  lockout after repeated failures is separate from rate limiting. Scan/fix/PR creation
  goes through dedupe + approval gates instead of unbounded triggering.
  The limiter keys on the client address taken from the **last** `X-Forwarded-For` hop —
  the address appended by the closest proxy, which is the only hop the edge vouches for
  (a client can prepend any address it likes, so the first hop is caller-controlled).
  The value must parse as an IP literal; anything else falls back to the transport peer
  and logs `forwarded_for_unparsable`, so attacker text never reaches a limiter key or
  an audit row. `CLIENT_IP_HOP=first` exists only for a proxy that overwrites the header
  outright. The bundled nginx **overwrites** the header with its peer address
  (`proxy_set_header X-Forwarded-For $remote_addr`) rather than appending. Do not
  publish the backend port directly in production — a caller reaching it without the
  proxy controls the header itself. The bundled Compose stack binds the published API
  port to `127.0.0.1` for exactly this reason; keep that binding (or omit the port
  entirely) on any shared host. On a managed platform the container is reachable only
  through the platform's TLS proxy, whose forwarded header is what the hop selection
  above relies on; audit rows use the same resolution as the limiter.
- **Secrets in findings** — scanner findings in a secret category are redacted
  (`[REDACTED:<kind>]`) before persistence; redaction counts are logged, never the values.

## 7. Audit trail

Every meaningful mutation writes an append-only `AuditEvent` in the same transaction —
including Code Intelligence actions (`github.installation_connected`, repository
changes, patch decisions, PR requests). The audit API is admin-only, and the trail has no
update or delete path.

## 8. Secret handling

| Secret | Where it lives | Notes |
| --- | --- | --- |
| `SECRET_KEY` | environment | signs JWTs and the GitHub install state |
| `GITHUB_APP_PRIVATE_KEY` | environment (PEM text) | never serialized to responses/logs |
| `GITHUB_WEBHOOK_SECRET` | environment | verify-only; rotate via the GitHub App page + restart |
| `LLM_API_KEY`, `SANDBOX_RUNNER_TOKEN` | environment | used server-side only |
| Demo passwords | seed module | refused entirely when `APP_ENV=production` |

Rules: never commit `.env`; rotate the webhook secret and App key via the documented
procedures (`docs/GITHUB_APP_SETUP.md` §8); treat any value that reached a log or an API
response as compromised and rotate it.

## 9. What is deliberately NOT possible

- Executing repository code outside a compliant sandbox.
- Auto-approving a patch, auto-merging a PR, or deploying from model output.
- Storing GitHub credentials in the database or the browser.
- One organization reading another organization's repositories, findings, patches or
  webhook events.
- A revoked installation continuing to scan (the webhook disconnects its repositories).
