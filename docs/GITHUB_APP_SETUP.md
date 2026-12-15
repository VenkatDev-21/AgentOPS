# GitHub App setup

Code Intelligence talks to GitHub through a **GitHub App**, never a personal access token.
Installations are organization-scoped, least-privilege and revocable from either side. An
installation is only stored after GitHub's own API confirms it, and webhooks are only
accepted with a valid HMAC signature. Nothing in this flow is simulated.

**Status in this build:** the full App client (RS256 App JWT → installation tokens), the
install callback, live verification, webhook verification + replay protection, repository
discovery/sync and PR creation for approved patches are implemented and unit-tested. What
requires *you* is creating the App on GitHub and providing the credentials — that step is
marked BLOCKED in `docs/IMPLEMENTATION_STATUS.md` until done.

---

## 1. Create the GitHub App

GitHub → Settings → Developer settings → GitHub Apps → **New GitHub App**.

| Setting | Value |
| --- | --- |
| GitHub App name | e.g. `AgentOps Code Intelligence (staging)` |
| Homepage URL | URL of your AgentOps frontend |
| Callback URL | `https://<host>/api/v1/code/github/callback` |
| Webhook · Active | checked |
| Webhook URL | `https://<host>/api/v1/code/github/webhook` |
| Webhook secret | generate: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| Repository permission · Contents | Read and write (discovery/sync, push-based scan triggers, fix branches, PRs) |
| Repository permission · Metadata | Read-only (mandatory) |
| Repository permission · Pull requests | Read and write |
| Subscribe to events | `installation`, `installation_repositories`, `push`, `pull_request` |
| Request user authorization during install | optional — this build does not use user OAuth tokens |

After creation, from the App's **General** page:

1. **Generate a private key** and keep the `.pem` file server-side only.
2. Note the numeric **App ID**.
3. Note the **slug** from the public link (`https://github.com/apps/<slug>`).
4. Client ID / Client Secret may be noted for future OAuth features; the current build does
   not call them.

Any URL handling can be adjusted later from *Advanced → Callback URL / Webhook*.

## 2. Configure the deployment

Set these in the backend environment (see `backend/.env.example`; in docker compose they
are passed through from the root `.env`):

| Variable | Required | Notes |
| --- | --- | --- |
| `GITHUB_APP_ID` | yes | numeric App ID; issuer of the App JWT |
| `GITHUB_APP_PRIVATE_KEY` | yes | RSA PEM private key; literal newlines, `\n` escapes, quoted values and whitespace-collapsed single-line values are normalized |
| `GITHUB_WEBHOOK_SECRET` | yes | the webhook secret from step 1; deliveries without a valid `X-Hub-Signature-256` are rejected |
| `GITHUB_APP_SLUG` | yes* | builds the "Install" button URL; `*` required for the install flow, not for webhook processing |
| `GITHUB_APP_CLIENT_ID` | no | reserved for future OAuth |
| `GITHUB_APP_CLIENT_SECRET` | no | reserved for future OAuth |
| `GITHUB_API_BASE` | no | override only for GitHub Enterprise Server |
| `GITHUB_OAUTH_BASE` | no | override only for GitHub Enterprise Server |

The deployment reports itself **configured** only when `GITHUB_APP_ID`,
`GITHUB_APP_PRIVATE_KEY` and `GITHUB_WEBHOOK_SECRET` are all set and the private
key parses as an RSA PEM key (`Settings.github_configured`).
`GET /api/v1/code/github/status` lists exactly which names are missing or need
correction. A malformed key is reported as a configuration problem (HTTP 503),
not an unhandled server error.

## 3. Connect an installation (admin)

1. Open **Code settings → GitHub App** (`/code/github`, admin only). The status card shows
   what is configured and what is missing.
2. Click **Install** — the button opens
   `{GITHUB_OAUTH_BASE}/apps/{GITHUB_APP_SLUG}/installations/new?state=<signed-token>`.
   The `state` is a short-lived JWT bound to your user and organization; it exists because
   the GitHub redirect carries no bearer token.
3. Choose the org and repositories on GitHub. GitHub redirects the browser to
   `GET /api/v1/code/github/callback?installation_id=…&state=…`.
4. The backend decodes the state, loads the user, and **verifies the installation with a
   live GitHub API call before storing anything**. A callback alone is never proof.
5. The browser lands on `/code/github?github=connected&installation_id=…` (or
   `?github=error&reason=…` with reasons like `invalid_state`, `unknown_user`); the page
   renders that outcome and cleans the query string.

**Connect by ID fallback.** If the redirect cannot reach your browser (headless setup,
proxy quirks), install the App on GitHub, then connect manually: `POST
/api/v1/code/github/installations` with `{"installation_id": <number>}`. The same live
verification runs.

## 4. Discover and import repositories

- `GET /api/v1/code/github/installations/{id}/repositories` — lists repositories the
  installation can access (live call with an installation token).
- `POST /api/v1/code/github/installations/{id}/sync` with `{"github_repo_ids": [...]}` —
  imports the selected repositories into AgentOps. The UI offers both on the GitHub page.

## 5. Webhooks

`POST /api/v1/code/github/webhook` is public but strictly verified:

- `X-Hub-Signature-256` must match `GITHUB_WEBHOOK_SECRET` (HMAC-SHA256 over the raw body).
- `X-GitHub-Delivery` is required; repeated deliveries are recorded as `duplicate` and not
  reprocessed.
- Every delivery is stored (`webhook_events`) with its status
  (`received → processed | ignored | failed | duplicate`).

Handled events:

| Event | Action |
| --- | --- |
| `ping` | acknowledged as `processed` with HTTP 200; no scan or configuration change |
| `installation` (`deleted`/`suspend`) | installation revoked/suspended; connected repositories are set `disconnected` and scanning disabled |
| `installation` (`unsuspend`) | installation active again |
| `installation_repositories` | removed repos disconnected; added repos imported (when credentials are configured) |
| `push` (branch) | queues a `sandbox`-mode scan for the pushed branch — only when a sandbox runner is configured; otherwise the delivery is recorded with an explicit note and **no** scan is queued |
| `pull_request` | updates the tracked PR record (`open`/`closed`/`merged`) for PRs AgentOps created |
| anything else | recorded, marked `ignored` with a reason |

## 6. Pull requests from approved patches

A patch can only open a PR when:

1. the patch status is `approved` (recorded human decision, with the
   "tests were not executed" acknowledgement for unvalidated patches),
2. no PR record exists for the patch yet,
3. the repository is still connected to an active installation, and
4. the fix branch **already exists on GitHub** — AgentOps does not push branches in this
   build; the operator pushes the validated patch, then retries with
   `head_branch_ready=true`. Missing preconditions are recorded as `blocked` reasons
   (`github_not_configured`, `fix_branch_not_pushed`), never silently dropped.

AgentOps never merges, never force-pushes and never deploys. PR state changes arrive via
the `pull_request` webhook.

## 7. Local development without a public URL

- Connecting an installation works locally: the live verification call is an *outbound*
  API call, and the callback redirect only needs `FRONTEND_ORIGIN` to be reachable by the
  browser doing the install.
- Webhook delivery needs a URL GitHub can reach. Either skip webhooks locally (connect by
  ID + manual sync still work) or tunnel (e.g. `ngrok http 8000`) and set the webhook URL
  to `https://<tunnel>/api/v1/code/github/webhook`.

## 8. Security notes

- The App private key and webhook secret exist only as environment variables on the
  server; they are never serialized into API responses, logs or the browser bundle.
- Installation tokens are minted per request server-side and never persisted.
- Rotating the webhook secret: update GitHub first or second, then the env var, and expect
  a brief window of rejected deliveries — each rejection is auditable in
  `webhook_events`.
- Rotating the private key: generate a new key on the App page, set the env var, restart
  the API. Old tokens die with the old key.
