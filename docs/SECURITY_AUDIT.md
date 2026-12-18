# Security Audit — AgentOPS Intelligence

**Date:** 2026-12-15  
**Scope:** authentication/authorization, secrets, webhooks, input handling, SSRF, redaction, sandbox posture, dependency advisories, deployment configuration.  
**Constraint:** Read-only production checks and local code/test verification only; no secrets exposed, no production settings changed.

---

## 1. Verified security controls

| Control | Status | Evidence |
| --- | --- | --- |
| Password hashing and authentication | **VERIFIED (tests)** | Argon2id via `pwdlib`; login/register/logout/change-password flows covered by `tests/test_auth.py` |
| JWT validation and session revocation | **VERIFIED (tests)** | JWT requires `exp`, `iat`, `sub`, `jti`, access type; token-version revocation checked in deps/tests |
| RBAC enforcement | **VERIFIED (tests)** | Admin/engineer (Developer) restrictions enforced server-side across code-intelligence, user, organization and audit routes; frontend RBAC tests cover action visibility |
| Organization isolation | **VERIFIED (tests)** | Cross-tenant access denied (404-style); multi-org/invite tests pass |
| Login rate limiting and lockout | **VERIFIED (tests)** | Dual-key login windows, in-process or Redis backend tested; account lockout behavior tested |
| Webhook authentication | **FIXED AND TESTED (local)** | HMAC-SHA256 over raw body with constant-time comparison; now verified **before** JSON parsing or DB access. Missing secret fails closed with 503; bad signature returns 401 |
| Webhook delivery deduplication | **VERIFIED (tests)** | Required `X-GitHub-Delivery`, unique constraint `uq_webhook_delivery_id`, repeated delivery recorded `duplicate` |
| Webhook ping handling | **FIXED AND TESTED (local)** | Signed app-level `ping` returns HTTP 200, `event=ping`, `status=processed`; no scan or config mutation |
| GitHub private key handling | **VERIFIED (tests)** | PEM normalization and RSA validation; invalid keys reported in GitHub status; tests in `tests/test_github_private_key.py` |
| GitHub install state binding | **VERIFIED (tests)** | One-time signed state JWT bound to user/organization; cross-org attachment refusal tested |
| Finding secret redaction | **VERIFIED (tests)** | Credential patterns including token/secret/key compounds and provider prefixes masked before persistence and on read |
| SSRF protection for service health checks | **VERIFIED (tests)** | Host allowlist plus private-range blocking; timeout and max-response bounds |
| Sandbox isolation posture | **BLOCKED by design (safe default)** | Execution disabled until isolated runner exists; failures recorded as `blocked` with explicit reasons, never simulated success |
| Secrets in repository | **VERIFIED** | `.audit/scan_committable_secrets.py`: 464 files scanned, 0 potential secrets; synthetic test credentials ignored |
| Security headers and CORS | **IMPLEMENTED** | Request-context middleware adds security headers; CORS origins are explicit configured list; production docs/openapi disabled |
| Error handling | **IMPLEMENTED** | Structured error envelope with request IDs; production validation prevents debug/short secret/SQLite runtime |

---

## 2. Changes made in this session

### 2.1 Signature verification before body parsing

**Before:** `github_webhook` parsed JSON first; malformed JSON with an invalid signature produced `422` instead of `401`, and JSON decoding occurred before HMAC verification.

**After:** The route reads the raw body, calls `require_valid_webhook_signature(body, signature)`, and only then decodes JSON. Any missing secret/invalid signature fails before parsing and before any database query.

**Regression test:** `test_webhook_verifies_signature_before_parsing_and_acknowledges_ping`.

### 2.2 Explicit ping acknowledgement

**Before:** `ping` without an installation/organization was recorded `ignored` with note "No organization owns this installation."

**After:** `_dispatch` handles `ping` first and returns without marking ignored/failed; the record completes as `processed` with `processed_at` set and no error note. GitHub receives HTTP 200.

### 2.3 Documentation correction

Corrected `docs/GITHUB_APP_SETUP.md` to reference the real `webhook_events` table rather than `github_webhook_events`.

---

## 3. Security findings and remaining risks

| # | Risk / finding | Severity | Status | Recommended action |
| --- | --- | --- | --- | --- |
| S1 | Supplied production administrator credentials returned `401 Invalid email or password` | Medium (verification blocker) | **Open** | Confirm/reset production admin credentials via authorized operator process; rotate temporary password; avoid repeated failed attempts |
| S2 | Production webhook delivery evidence unavailable (no screenshot/log/DB access) | Medium (verification gap) | **Open** | Capture GitHub delivery HTTP 200 body, Render log line, and `webhook_events` row after deploying hardening and warming Render |
| S3 | Render Free instance sleeps after ~15 min idle; GitHub webhook timeout can fire during ~50–60s cold start | Medium (availability) | **Open** | Warm before test; use always-on Render plan or keep-alive monitor for reliable webhook reception |
| S4 | GitHub App subscriptions reported as `installation_target`, `pull_request`, `push`; backend expects `installation`, `installation_repositories`, `push`, `pull_request` | Medium (functional/config) | **Open — MANUAL ACTION REQUIRED** | Add `installation` and `installation_repositories` in GitHub App settings; `installation_target` is not handled and will be ignored |
| S5 | Frontend dependency advisories: 8 total (2 critical, 2 high, 4 moderate); `react-router-dom` production dependency has high/moderate advisories | High (dependency) | **Open — MANUAL ACTION REQUIRED** | Evaluate controlled upgrade to `react-router-dom@7.18.7` and Vite/Vitest major versions with full build/test/E2E verification; do not blind-upgrade |
| S6 | Rate limiting is in-process when `RATE_LIMIT_BACKEND=memory` (production default) | Low–Medium | **Accepted / configurable** | Use `RATE_LIMIT_BACKEND=redis` with `REDIS_URL` when running multiple API instances |
| S7 | No isolated sandbox runner; real scans blocked | High (capability) | **Blocked by design** | Keep `SANDBOX_EXECUTION_ENABLED=false`; provision runner meeting `docs/SANDBOX_SECURITY.md`; do not enable without verification |
| S8 | No production background worker; queued scans do not execute | Medium (functional) | **Open — BLOCKED** | Provision Render worker or scheduled worker; confirm dedicated env excludes LLM keys |
| S9 | Webhook duplicate handling overwrites prior delivery status with `duplicate`; concurrent same-ID race not fully contained | Low | **Accepted observation** | Consider preserving original outcome in note/metadata and handling unique-race with rollback/re-read if webhook auditing becomes critical |
| S10 | Webhook delivery records have no listing API/UI; verification requires DB access | Low (ops) | **Accepted observation** | Add admin-only read endpoint if audit usability is needed |
| S11 | Bandit and pip-audit not installed locally; Docker daemon unavailable | Low (tooling) | **Not verified** | Install tools in CI/Dev environment; run container runtime checks where daemon is available |
| S12 | Organizations/invites UI missing (API-only) | Low (feature gap) | **Not implemented** | Add admin screens if multi-org self-service is required |
| S13 | Production artifact storage not configured (`CODE_ARTIFACT_DIR` empty) | Low (feature gap) | **Blocked / not configured** | Attach persistent Render disk if artifact retrieval is required |

---

## 4. Positive security observations

- Webhook secret and GitHub private key are never returned by API responses; GitHub status exposes only configured/missing variable names.
- The webhook endpoint fails closed when `GITHUB_WEBHOOK_SECRET` is absent; unsigned deliveries are rejected.
- Production runtime validation rejects default/short `SECRET_KEY`, debug mode, SQLite, and missing LLM credentials.
- CORS origins are configured explicitly and are not wildcarded by default.
- Finding redaction covers multiple secret shapes, including an `API_TOKEN` regression previously fixed.
- Sandbox execution is disabled and failures are surfaced honestly as `blocked`; no fake scan success is recorded.
- Secret scan over committable files found zero potential secrets.

---

## 5. Credential handling reminder

The production administrator credentials supplied in chat were invalid for login and were not written to source, documentation, logs, or reports. **Rotate/replace any temporary administrator password** and remove `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` from Render once the intended account exists.
