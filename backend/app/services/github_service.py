"""GitHub App integration.

Implemented for real:

* App JWT (RS256) and short-lived installation tokens.
* Installation metadata, repository discovery and synchronization.
* Webhook HMAC verification, delivery de-duplication and event handling.

Not claimed: anything that has not been exercised against GitHub. Without App
credentials the API returns 503 with the exact missing settings and the UI shows
a setup screen. Nothing reports "connected" without a stored, verified
installation.
"""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from datetime import timedelta
from typing import Any
from urllib.parse import quote

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
    UnprocessableError,
)
from app.core.github_private_key import (
    is_valid_github_private_key,
    normalize_github_private_key,
)
from app.core.timeutils import ensure_utc, utcnow
from app.db.models.code import (
    GithubInstallation,
    GithubInstallState,
    PullRequestRecord,
    Repository,
    RepositoryAuditEvent,
    WebhookEvent,
)
from app.db.models.enums import (
    PullRequestStatus,
    RepositoryStatus,
    ScanJobStatus,
    ScanTrigger,
    WebhookStatus,
)
from app.db.models.identity import User
from app.repositories.code_intelligence import RepositoryRepository
from app.services.audit_service import record_audit
from app.services.code_audit import record_repo_event
from app.services.scan_queue import enqueue_scan


class GithubNotConfigured(RuntimeError):
    pass


class GithubApiError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class GithubBranchNotFound(RuntimeError):
    """The head branch was verified against GitHub and does not exist."""


def verify_webhook_signature(body: bytes, signature: str | None, secret: str) -> bool:
    """Constant-time check of ``X-Hub-Signature-256``."""
    if not signature or not signature.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={expected}", signature)


def require_valid_webhook_signature(body: bytes, signature: str | None) -> None:
    """Fail closed before any body parsing or database work."""
    if not settings.github_webhook_secret:
        raise ServiceUnavailableError(
            "GITHUB_WEBHOOK_SECRET is not configured; unsigned deliveries are rejected."
        )
    if not verify_webhook_signature(body, signature, settings.github_webhook_secret):
        raise AuthenticationError("Invalid GitHub webhook signature.")


_STATE_TYPE = "github_install"
_STATE_TTL_MINUTES = 15


def build_install_state(db: Session, actor: User) -> str:
    """Signed, short-lived, one-time state so a browser redirect can be attributed.

    The JWT carries the ``jti`` of a persisted ``github_install_states`` row.
    The callback burns that row the moment the state is decoded, so a captured
    state value can never be replayed, and minting a new state revokes any
    earlier one the same user still has pending (finding F2).
    """
    now = utcnow()
    expires_at = now + timedelta(minutes=_STATE_TTL_MINUTES)
    for stale in db.execute(
        select(GithubInstallState).where(
            GithubInstallState.user_id == actor.id,
            GithubInstallState.consumed_at.is_(None),
        )
    ).scalars().all():
        db.delete(stale)
    row = GithubInstallState(
        organization_id=actor.organization_id,
        user_id=actor.id,
        jti=uuid.uuid4().hex,
        expires_at=expires_at,
    )
    db.add(row)
    db.commit()
    payload = {
        "sub": str(actor.id),
        "org_id": str(actor.organization_id),
        "jti": row.jti,
        "type": _STATE_TYPE,
        "iat": now,
        "exp": expires_at,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_install_state(db: Session, state: str) -> tuple[uuid.UUID, uuid.UUID]:
    """Decode and consume a one-time installation state (finding F2).

    Consumption is committed immediately and unconditionally: even if the
    installation connection afterwards fails, the same state value can never
    start a second attempt. Signature, type, row existence, expiry and the
    user/organization binding are all verified before anything is returned.
    """
    try:
        raw = jwt.decode(state, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid or expired GitHub installation state.") from exc
    if raw.get("type") != _STATE_TYPE:
        raise AuthenticationError("Invalid GitHub installation state.")
    try:
        user_id = uuid.UUID(str(raw["sub"]))
        organization_id = uuid.UUID(str(raw["org_id"]))
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Invalid GitHub installation state.") from exc

    jti = str(raw.get("jti") or "")
    row = None
    if jti:
        row = db.execute(
            select(GithubInstallState).where(GithubInstallState.jti == jti)
        ).scalars().first()
    if row is None:
        raise AuthenticationError("This installation state has been revoked.")
    if row.consumed_at is not None:
        raise AuthenticationError("This installation state has already been used.")
    if row.user_id != user_id or row.organization_id != organization_id:
        raise AuthenticationError("This installation state does not match its holder.")
    expires_at = ensure_utc(row.expires_at)
    if expires_at is not None and expires_at <= utcnow():
        raise AuthenticationError("This installation state has expired.")

    row.consumed_at = utcnow()
    db.commit()
    return user_id, organization_id


class GithubAppClient:
    """Minimal GitHub App REST client. No credentials ever leave this process."""

    def __init__(
        self,
        *,
        app_id: str | None = None,
        private_key: str | None = None,
        api_base: str | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.app_id = app_id or settings.github_app_id
        self.private_key = private_key or settings.github_app_private_key
        self.api_base = (api_base or settings.github_api_base).rstrip("/")
        self.timeout = timeout

    def _require(self) -> None:
        if not self.app_id or not self.private_key:
            raise GithubNotConfigured("GitHub App id and private key are not configured.")

    def _key(self) -> str:
        # Deployment platforms commonly collapse or quote PEM values.
        return normalize_github_private_key(self.private_key)

    def app_jwt(self) -> str:
        self._require()
        key = self._key()
        if not is_valid_github_private_key(key):
            raise GithubNotConfigured(
                "GITHUB_APP_PRIVATE_KEY is not a valid RSA PEM private key. "
                "Use the private key generated in the GitHub App settings, not the "
                "public key, and restart the service after updating it."
            )
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 540, "iss": self.app_id}
        try:
            return jwt.encode(payload, key, algorithm="RS256")
        except (jwt.PyJWTError, TypeError, ValueError, AttributeError) as exc:
            raise GithubNotConfigured(
                "GITHUB_APP_PRIVATE_KEY is not a valid RSA PEM private key. "
                "Use the private key generated in the GitHub App settings, not the "
                "public key, and restart the service after updating it."
            ) from exc

    def _request(
        self, method: str, path: str, *, token: str, json: dict | None = None
    ) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        try:
            with httpx.Client(base_url=self.api_base, timeout=self.timeout) as client:
                response = client.request(method, path, headers=headers, json=json)
        except httpx.HTTPError as exc:
            raise GithubApiError(0, f"GitHub request failed: {exc}") from exc
        if response.status_code >= 400:
            detail = response.text[:300]
            raise GithubApiError(response.status_code, f"GitHub API error: {detail}")
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def get_installation(self, installation_id: int) -> dict[str, Any]:
        return self._request(
            "GET", f"/app/installations/{installation_id}", token=self.app_jwt()
        )

    def installation_token(self, installation_id: int) -> str:
        data = self._request(
            "POST", f"/app/installations/{installation_id}/access_tokens", token=self.app_jwt()
        )
        token = data.get("token")
        if not token:
            raise GithubApiError(0, "GitHub did not return an installation token.")
        return str(token)

    def list_repositories(self, installation_id: int) -> list[dict[str, Any]]:
        token = self.installation_token(installation_id)
        repositories: list[dict[str, Any]] = []
        for page in range(1, 11):
            data = self._request(
                "GET",
                f"/installation/repositories?per_page=100&page={page}",
                token=token,
            )
            batch = data.get("repositories") or []
            repositories.extend(batch)
            if len(batch) < 100:
                break
        return repositories

    def branch_exists(
        self, installation_id: int, *, owner: str, repo: str, branch: str
    ) -> bool:
        token = self.installation_token(installation_id)
        encoded = quote(branch, safe="")
        try:
            self._request(
                "GET",
                f"/repos/{owner}/{repo}/branches/{encoded}",
                token=token,
            )
        except GithubApiError as exc:
            # 404 means the branch is absent; 409 means the repository has no
            # commits yet, so no branch can exist either.
            if exc.status_code in {404, 409}:
                return False
            raise
        return True

    def create_pull_request(
        self,
        installation_id: int,
        *,
        owner: str,
        repo: str,
        head: str,
        base: str,
        title: str,
        body: str,
    ) -> dict[str, Any]:
        token = self.installation_token(installation_id)
        return self._request(
            "POST",
            f"/repos/{owner}/{repo}/pulls",
            token=token,
            json={"head": head, "base": base, "title": title, "body": body},
        )


class GithubService:
    def __init__(self, db: Session, client: GithubAppClient | None = None) -> None:
        self.db = db
        self.client = client or GithubAppClient()
        self.repositories = RepositoryRepository(db)

    # ----------------------------------------------------------------- status
    def status(self, actor: User) -> dict[str, Any]:
        installs = self._installation_count(actor.organization_id)
        repos = self.repositories.count_for_org(actor.organization_id)
        configured = settings.github_configured
        if configured:
            note = "Credentials are configured. Connect an installation to discover repositories."
        elif settings.github_app_private_key and not settings.github_private_key_valid:
            note = (
                "GITHUB_APP_PRIVATE_KEY is set but is not a valid RSA PEM private key. "
                "Upload the private key generated by the GitHub App, not the public key, "
                "and restart the service after updating it."
            )
        else:
            note = (
                "A GitHub App installation is required. AgentOps never stores personal access "
                "tokens and never exposes App credentials to the browser."
            )
        return {
            "configured": configured,
            "missing_settings": settings.github_missing_settings if not configured else [],
            "app_slug": settings.github_app_slug,
            "install_url": (
                self.install_url(build_install_state(self.db, actor))
                if configured and settings.github_app_slug
                else None
            ),
            "webhook_path": f"{settings.api_v1_prefix}/code/github/webhook",
            "installations": installs,
            "repositories": repos,
            "docs": "docs/GITHUB_APP_SETUP.md",
            "note": note,
        }

    def install_url(self, state: str | None = None) -> str | None:
        if not settings.github_app_slug:
            return None
        base = f"{settings.github_oauth_base.rstrip('/')}/apps/{settings.github_app_slug}/installations/new"
        return f"{base}?state={state}" if state else base

    def list_installations(self, actor: User) -> list[GithubInstallation]:
        stmt = (
            select(GithubInstallation)
            .where(GithubInstallation.organization_id == actor.organization_id)
            .order_by(GithubInstallation.created_at.desc())
        )
        return list(self.db.execute(stmt).scalars().all())

    def _installation_count(self, organization_id: uuid.UUID) -> int:
        stmt = select(GithubInstallation).where(
            GithubInstallation.organization_id == organization_id,
            GithubInstallation.status == "active",
        )
        return len(list(self.db.execute(stmt).scalars().all()))

    def _get_installation(self, organization_id: uuid.UUID, installation_id: int) -> GithubInstallation:
        stmt = select(GithubInstallation).where(
            GithubInstallation.organization_id == organization_id,
            GithubInstallation.installation_id == installation_id,
        )
        installation = self.db.execute(stmt).scalars().first()
        if installation is None:
            raise NotFoundError("GitHub installation not found for this organization.")
        return installation

    # ------------------------------------------------------------- lifecycle
    def connect_installation(
        self, actor: User, installation_id: int, request=None
    ) -> GithubInstallation:
        """Verify the installation with GitHub, then persist it.

        This is the only place a connection is created, and it always performs a
        live API call first. A callback alone is not proof of installation.
        """
        if not settings.github_configured:
            raise ServiceUnavailableError(
                "GitHub App credentials are not configured on this deployment.",
                details={"missing": settings.github_missing_settings},
            )
        # An installation belongs to exactly one organization. Refuse to attach
        # one that another organization already claims, before any GitHub call.
        claimed = self.db.execute(
            select(GithubInstallation).where(
                GithubInstallation.installation_id == installation_id,
                GithubInstallation.organization_id != actor.organization_id,
                GithubInstallation.status.in_(("active", "suspended")),
            )
        ).scalars().first()
        if claimed is not None:
            raise ConflictError("This installation is already connected to another organization.")
        try:
            data = self.client.get_installation(installation_id)
        except GithubNotConfigured as exc:
            raise ServiceUnavailableError(str(exc)) from exc
        except GithubApiError as exc:
            raise ServiceUnavailableError(
                "GitHub rejected the installation lookup.",
                details={"status": exc.status_code, "reason": str(exc)[:300]},
            ) from exc

        account = data.get("account") or {}
        installation = self._upsert_installation(actor.organization_id, data)
        self._audit(
            actor.organization_id,
            None,
            action="github.installation_connected",
            entity_type="github_installation",
            entity_id=str(installation.id),
            description=f"Connected GitHub installation {installation.installation_id}",
            actor=actor,
            data={"account": account.get("login")},
        )
        record_audit(
            self.db,
            action="code.github_connected",
            entity_type="github_installation",
            entity_id=installation.id,
            description=f"GitHub installation {installation.installation_id} connected",
            actor=actor,
            request=request,
        )
        self.db.commit()
        return installation

    def disconnect_installation(self, actor: User, installation_id: int) -> GithubInstallation:
        installation = self._get_installation(actor.organization_id, installation_id)
        installation.status = "revoked"
        for repo in self.repositories.all_for_org(actor.organization_id):
            if repo.installation_id == installation.id:
                repo.status = RepositoryStatus.DISCONNECTED
                repo.scan_enabled = False
        self._audit(
            actor.organization_id,
            None,
            action="github.installation_revoked",
            entity_type="github_installation",
            entity_id=str(installation.id),
            description=f"Disconnected installation {installation_id}",
            actor=actor,
        )
        self.db.commit()
        return installation

    def discover(self, actor: User, installation_id: int) -> dict[str, Any]:
        installation = self._get_installation(actor.organization_id, installation_id)
        if installation.status != "active":
            raise ConflictError(
                f"GitHub installation is {installation.status}. Reconnect it before discovery.",
                details={"status": installation.status},
            )
        if not settings.github_configured:
            raise ServiceUnavailableError(
                "GitHub App credentials are not configured.",
                details={"missing": settings.github_missing_settings},
            )
        try:
            remote = self.client.list_repositories(installation_id)
        except GithubNotConfigured as exc:
            raise ServiceUnavailableError(str(exc)) from exc
        except GithubApiError as exc:
            raise ServiceUnavailableError(
                "GitHub repository discovery failed.",
                details={"status": exc.status_code, "reason": str(exc)[:300]},
            ) from exc
        repositories = [
            {
                "github_repo_id": item.get("id"),
                "full_name": item.get("full_name"),
                "default_branch": item.get("default_branch") or "main",
                "private": bool(item.get("private")),
                "language": (item.get("language") or "").lower() or None,
                "html_url": item.get("html_url"),
                "clone_url": item.get("clone_url"),
                "description": item.get("description") or "",
                "archived": bool(item.get("archived")),
            }
            for item in remote
            if item.get("id") and item.get("full_name")
        ]
        return {
            "installation_id": installation.installation_id,
            "account_login": installation.account_login,
            "total": len(repositories),
            "repositories": repositories,
            "note": "Only repositories granted to this installation are returned by GitHub.",
        }

    def test_installation(self, actor: User, installation_id: int) -> dict[str, Any]:
        """Verify a stored installation with GitHub without mutating it."""
        installation = self._get_installation(actor.organization_id, installation_id)
        base: dict[str, Any] = {
            "configured": settings.github_configured,
            "installation_id": installation.installation_id,
            "account_login": installation.account_login,
            "account_type": installation.account_type,
            "permissions": dict(installation.permissions or {}),
            "repository_selection": installation.repository_selection,
            "status": installation.status,
            "last_synced_at": installation.last_synced_at,
        }
        if not settings.github_configured:
            return {
                **base,
                "verified": False,
                "message": (
                    "GitHub App credentials are not configured; the connection cannot be "
                    "verified. Missing: " + ", ".join(settings.github_missing_settings)
                ),
            }
        if installation.status != "active":
            return {
                **base,
                "verified": False,
                "message": (
                    f"Installation is {installation.status}; reconnect it in GitHub before testing."
                ),
            }
        try:
            data = self.client.get_installation(installation_id)
        except GithubNotConfigured as exc:
            return {**base, "verified": False, "message": str(exc)[:300]}
        except GithubApiError as exc:
            return {
                **base,
                "verified": False,
                "message": f"GitHub rejected the installation lookup (HTTP {exc.status_code}).",
            }
        account = data.get("account") or {}
        permissions = data.get("permissions")
        repository_selection = data.get("repository_selection")
        return {
            **base,
            "verified": True,
            "account_login": account.get("login") or base["account_login"],
            "account_type": account.get("type") or base["account_type"],
            "permissions": permissions if isinstance(permissions, dict) else base["permissions"],
            "repository_selection": repository_selection or base["repository_selection"],
            "message": "GitHub App installation verified with a live installation lookup.",
        }

    def sync_repositories(
        self, actor: User, installation_id: int, repo_ids: list[int] | None = None
    ) -> dict[str, int]:
        installation = self._get_installation(actor.organization_id, installation_id)
        if installation.status != "active":
            raise ConflictError(
                f"GitHub installation is {installation.status}. Reconnect it before syncing.",
                details={"status": installation.status},
            )
        if not settings.github_configured:
            raise ServiceUnavailableError(
                "GitHub App credentials are not configured.",
                details={"missing": settings.github_missing_settings},
            )
        try:
            remote = self.client.list_repositories(installation_id)
        except GithubNotConfigured as exc:
            raise ServiceUnavailableError(str(exc)) from exc
        except GithubApiError as exc:
            raise ServiceUnavailableError(
                "GitHub repository discovery failed.",
                details={"status": exc.status_code, "reason": str(exc)[:300]},
            ) from exc

        requested_ids = set(repo_ids) if repo_ids else None
        selected = [
            item
            for item in remote
            if item.get("id") is not None
            and item.get("full_name")
            and (requested_ids is None or item.get("id") in requested_ids)
        ]
        added = 0
        updated = 0
        for item in selected:
            _, created = self._upsert_repository(actor.organization_id, installation, item)
            added += 1 if created else 0
            updated += 0 if created else 1
        installation.last_synced_at = utcnow()
        self._audit(
            actor.organization_id,
            None,
            action="github.repositories_synced",
            entity_type="github_installation",
            entity_id=str(installation.id),
            description=f"Synchronized {added + updated} repositories",
            actor=actor,
            data={"added": added, "updated": updated},
        )
        self.db.commit()
        return {"added": added, "updated": updated, "total": added + updated}

    # ---------------------------------------------------------------- webhook
    def handle_webhook(
        self,
        *,
        body: bytes,
        signature: str | None,
        event: str,
        delivery_id: str | None,
        payload: dict[str, Any],
    ) -> WebhookEvent:
        require_valid_webhook_signature(body, signature)
        if not delivery_id:
            raise UnprocessableError("Missing X-GitHub-Delivery header.")

        existing = self.db.execute(
            select(WebhookEvent).where(WebhookEvent.delivery_id == delivery_id)
        ).scalars().first()
        if existing is not None:
            existing.status = WebhookStatus.DUPLICATE
            self.db.commit()
            return existing

        installation_id = self._installation_id_from(payload)
        organization_id = self._org_for_installation(installation_id)
        record = WebhookEvent(
            organization_id=organization_id,
            installation_id=installation_id,
            delivery_id=delivery_id[:80],
            event=event[:80],
            action=(str(payload.get("action"))[:80] if payload.get("action") else None),
            status=WebhookStatus.RECEIVED,
            payload=payload,
            received_at=utcnow(),
        )
        self.db.add(record)
        self.db.flush()

        try:
            note = self._dispatch(record, event, payload, organization_id, installation_id)
            if record.status != WebhookStatus.IGNORED:
                record.status = WebhookStatus.PROCESSED
            record.processed_at = utcnow()
            if note:
                record.error = note[:4000]
        except Exception as exc:  # recorded, never retried silently
            record.status = WebhookStatus.FAILED
            record.error = str(exc)[:4000]
            record.processed_at = utcnow()
        self.db.commit()
        return record

    def _dispatch(
        self,
        record: WebhookEvent,
        event: str,
        payload: dict[str, Any],
        organization_id: uuid.UUID | None,
        installation_id: int | None,
    ) -> str | None:
        if event == "ping":
            # App-level pings carry no installation. Acknowledge them as processed
            # so GitHub's delivery check succeeds without requiring organization state.
            return None

        if organization_id is None or installation_id is None:
            record.status = WebhookStatus.IGNORED
            return "No organization owns this installation."
        installation = self._installation_by_number(organization_id, installation_id)

        if event == "installation":
            action = payload.get("action")
            if installation is None:
                record.status = WebhookStatus.IGNORED
                return "Installation is not connected through the callback yet."
            if action in {"deleted", "suspend"}:
                installation.status = "revoked" if action == "deleted" else "suspended"
                installation.suspended_at = utcnow() if action == "suspend" else None
                for repo in self.repositories.all_for_org(organization_id):
                    if repo.installation_id == installation.id:
                        repo.scan_enabled = False
                        repo.status = RepositoryStatus.DISCONNECTED
                return f"Installation {action} handled."
            if action == "unsuspend":
                installation.status = "active"
                installation.suspended_at = None
                return "Installation unsuspended."
            return None

        if installation is None:
            record.status = WebhookStatus.IGNORED
            return "Unknown installation."

        if event == "installation_repositories":
            added = payload.get("repositories_added") or []
            removed = payload.get("repositories_removed") or []
            changed = False
            for item in removed:
                repo = self.repositories.get_by(
                    organization_id=organization_id, github_repo_id=item.get("id")
                )
                if repo is not None:
                    # Never delete rows: historical scans, findings and audits
                    # stay attached. The repository is only disconnected.
                    repo.status = RepositoryStatus.DISCONNECTED
                    repo.scan_enabled = False
                    record_repo_event(
                        self.db,
                        organization_id=organization_id,
                        action="github.repository_removed",
                        entity_type="repository",
                        entity_id=repo.id,
                        repository_id=repo.id,
                        description=(
                            f"Repository {repo.full_name} was removed from GitHub "
                            "installation access; history retained"
                        ),
                        data={"github_repo_id": item.get("id")},
                    )
                    changed = True
            if not settings.github_configured:
                # Removals are fully applied locally and need no GitHub
                # credentials. Stamp the sync before the credential-less
                # return so processed removals are reflected; skipped
                # additions leave it untouched when nothing changed.
                if changed:
                    installation.last_synced_at = utcnow()
                return "Repositories changed; credential missing so additions were not synchronized."
            for item in added:
                if item.get("id") and item.get("full_name"):
                    full = dict(item)
                    full.setdefault("owner", {"login": full["full_name"].split("/")[0]})
                    full.setdefault("name", full["full_name"].split("/")[-1])
                    repo, created = self._upsert_repository(
                        organization_id, installation, full
                    )
                    record_repo_event(
                        self.db,
                        organization_id=organization_id,
                        action="github.repository_added",
                        entity_type="repository",
                        entity_id=repo.id,
                        repository_id=repo.id,
                        description=(
                            f"Repository {repo.full_name} "
                            f"{'added to' if created else 'confirmed on'} installation access"
                        ),
                        data={"github_repo_id": repo.github_repo_id, "created": created},
                    )
                    changed = True
            if changed:
                installation.last_synced_at = utcnow()
            return None

        if event == "push":
            return self._on_push(record, payload, organization_id)

        if event == "pull_request":
            return self._on_pull_request(payload, organization_id)

        record.status = WebhookStatus.IGNORED
        return f"Event '{event}' is recorded but not acted on."

    def _on_push(
        self, record: WebhookEvent, payload: dict[str, Any], organization_id: uuid.UUID
    ) -> str | None:
        """Record a push and enqueue work without conflating ack with execution.

        The webhook stays ``processed`` once it has been safely accepted; the
        scan job carries the real execution state (``queued`` or ``blocked``).
        Nothing here marks a scan succeeded.
        """
        repo_data = payload.get("repository") or {}
        full_name = str(repo_data.get("full_name") or "").strip().lower()
        ref = str(payload.get("ref") or "")
        if not full_name or not ref.startswith("refs/heads/"):
            record.status = WebhookStatus.IGNORED
            return "Not a branch push."
        repo = self.repositories.get_by(organization_id=organization_id, full_name=full_name)
        if repo is None or not repo.scan_enabled or repo.status != RepositoryStatus.ACTIVE:
            record.status = WebhookStatus.IGNORED
            return "Repository is not registered or scanning is disabled."
        branch = ref.removeprefix("refs/heads/")
        commit = str(payload.get("after") or "") or None
        job, deduplicated = enqueue_scan(
            self.db,
            repo,
            mode="sandbox",
            trigger=ScanTrigger.WEBHOOK,
            branch=branch,
            commit_sha=commit,
            allow_blocked=True,
        )
        if job is None:
            record.status = WebhookStatus.IGNORED
            return "Push received; no scan job could be created."
        job_status = str(job.status)
        if deduplicated:
            record_repo_event(
                self.db,
                organization_id=organization_id,
                action="scan.deduplicated",
                entity_type="scan_job",
                entity_id=job.id,
                repository_id=repo.id,
                description=f"Push on {branch} reused active scan job {job.id}",
                actor_label="github-webhook",
                data={"branch": branch, "commit_sha": commit, "status": job_status},
            )
            return f"Push received; reusing active scan job {job.id} (status: {job_status})."
        if job.status == ScanJobStatus.BLOCKED:
            record_repo_event(
                self.db,
                organization_id=organization_id,
                action="scan.blocked",
                entity_type="scan_job",
                entity_id=job.id,
                repository_id=repo.id,
                description=f"Push on {branch} blocked: {job.blocked_reason}",
                actor_label="github-webhook",
                data={
                    "branch": branch,
                    "commit_sha": commit,
                    "reason": job.blocked_reason,
                },
            )
            return (
                f"Push received; scan blocked ({job.blocked_reason}). "
                "No scan was executed."
            )
        record_repo_event(
            self.db,
            organization_id=organization_id,
            action="scan.queued",
            entity_type="scan_job",
            entity_id=job.id,
            repository_id=repo.id,
            description=f"Push on {branch} queued scan job {job.id}",
            actor_label="github-webhook",
            data={"branch": branch, "commit_sha": commit, "status": job_status},
        )
        return f"Push received; scan job {job.id} queued. No scan has run yet."

    def _on_pull_request(
        self, payload: dict[str, Any], organization_id: uuid.UUID
    ) -> str | None:
        repo_data = payload.get("repository") or {}
        pr_data = payload.get("pull_request") or {}
        full_name = str(repo_data.get("full_name") or "")
        number = pr_data.get("number")
        if not full_name or not isinstance(number, int):
            return "Pull request payload incomplete."
        repo = self.repositories.get_by(organization_id=organization_id, full_name=full_name.lower())
        if repo is None:
            return "Repository is not registered."
        record = self.db.execute(
            select(PullRequestRecord).where(
                PullRequestRecord.repository_id == repo.id,
                PullRequestRecord.number == number,
            )
        ).scalars().first()
        if record is None:
            return "Pull request is not tracked by AgentOps."
        merged = bool(pr_data.get("merged"))
        state = str(pr_data.get("state") or "open")
        if merged:
            record.status = PullRequestStatus.MERGED
            record.merged_at = utcnow()
        elif state == "closed":
            record.status = PullRequestStatus.CLOSED
            record.closed_at = utcnow()
        else:
            record.status = PullRequestStatus.OPEN
        record.url = pr_data.get("html_url") or record.url
        record.last_synced_at = utcnow()
        return None

    # ---------------------------------------------------------------- helpers
    def _upsert_installation(
        self, organization_id: uuid.UUID, data: dict[str, Any]
    ) -> GithubInstallation:
        installation_id = int(data.get("id") or 0)
        stmt = select(GithubInstallation).where(
            GithubInstallation.organization_id == organization_id,
            GithubInstallation.installation_id == installation_id,
        )
        installation = self.db.execute(stmt).scalars().first()
        account = data.get("account") or {}
        values = {
            "account_login": str(account.get("login") or "unknown")[:160],
            "account_type": str(account.get("type") or "Organization")[:40],
            "status": "active",
            "repository_selection": str(data.get("repository_selection") or "selected")[:24],
            "permissions": data.get("permissions") or {},
            "events": data.get("events") or [],
            "suspended_at": None,
        }
        if installation is None:
            installation = GithubInstallation(
                organization_id=organization_id,
                installation_id=installation_id,
                **values,
            )
            self.db.add(installation)
        else:
            for key, value in values.items():
                setattr(installation, key, value)
        self.db.flush()
        return installation

    def _upsert_repository(
        self,
        organization_id: uuid.UUID,
        installation: GithubInstallation,
        item: dict[str, Any],
    ) -> tuple[Repository, bool]:
        full_name = str(item.get("full_name") or "").strip().lower()
        github_repo_id = item.get("id")
        if not full_name or "/" not in full_name or github_repo_id is None:
            raise ValueError("Repository metadata must include id and full_name.")
        owner, _, name = full_name.partition("/")
        repo = self.repositories.get_by(
            organization_id=organization_id, github_repo_id=github_repo_id
        )
        if repo is None:
            # A repository registered manually with the same name can be
            # linked to GitHub on first sync instead of violating the unique
            # (organization_id, full_name) constraint.
            repo = self.repositories.get_by_full_name(organization_id, full_name)
        created = repo is None
        if repo is None:
            repo = Repository(
                organization_id=organization_id,
                full_name=full_name,
                name=name or full_name,
                owner=owner,
                is_demo=False,
            )
            self.db.add(repo)
        was_archived = bool(repo.is_archived) if not created else False
        was_disconnected = (
            not created and str(repo.status) == RepositoryStatus.DISCONNECTED
        )
        language = str(item.get("language") or "").strip().lower()
        repo.installation_id = installation.id
        repo.github_repo_id = github_repo_id
        repo.full_name = full_name
        repo.owner = owner
        repo.name = name or full_name
        repo.default_branch = str(item.get("default_branch") or repo.default_branch or "main")
        repo.description = str(item.get("description") or "")[:2000]
        repo.html_url = item.get("html_url") or repo.html_url
        repo.clone_url = item.get("clone_url") or repo.clone_url
        repo.is_private = bool(item.get("private", True))
        repo.is_archived = bool(item.get("archived", False))
        repo.status = RepositoryStatus.ACTIVE
        if repo.is_archived:
            repo.scan_enabled = False
        elif created or was_disconnected or was_archived:
            repo.scan_enabled = True
        # Existing active repositories keep their manually configured
        # scan_enabled flag; a sync must not silently re-enable scanning.
        if language:
            repo.language = _normalize_language(language)
        self.db.flush()
        return repo, created

    def _installation_by_number(
        self, organization_id: uuid.UUID, installation_id: int
    ) -> GithubInstallation | None:
        stmt = select(GithubInstallation).where(
            GithubInstallation.organization_id == organization_id,
            GithubInstallation.installation_id == installation_id,
        )
        return self.db.execute(stmt).scalars().first()

    @staticmethod
    def _installation_id_from(payload: dict[str, Any]) -> int | None:
        installation = payload.get("installation") or {}
        value = installation.get("id")
        return int(value) if value else None

    def _org_for_installation(self, installation_id: int | None) -> uuid.UUID | None:
        if installation_id is None:
            return None
        stmt = (
            select(GithubInstallation)
            .where(GithubInstallation.installation_id == installation_id)
            .order_by(GithubInstallation.created_at.desc())
        )
        rows = list(self.db.execute(stmt).scalars().all())
        if not rows:
            return None
        # A revoked historical row must not shadow the organization that now
        # owns an active or suspended installation with the same number.
        for row in rows:
            if row.status in ("active", "suspended"):
                return row.organization_id
        return rows[0].organization_id

    def _audit(
        self,
        organization_id: uuid.UUID,
        repository_id: uuid.UUID | None,
        *,
        action: str,
        entity_type: str,
        entity_id: str,
        description: str,
        actor: User | None,
        data: dict | None = None,
    ) -> None:
        self.db.add(
            RepositoryAuditEvent(
                organization_id=organization_id,
                repository_id=repository_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id[:64],
                description=description[:500],
                actor_id=actor.id if actor else None,
                actor_label=(actor.email if actor else "system")[:160],
                data=data or {},
            )
        )

    # ------------------------------------------------------------ pull request
    def branch_exists(
        self,
        *,
        installation: GithubInstallation,
        repository: Repository,
        branch: str,
    ) -> bool:
        """Ask GitHub whether the branch exists; never trust a client assertion."""
        try:
            return self.client.branch_exists(
                installation.installation_id,
                owner=repository.owner,
                repo=repository.name,
                branch=branch,
            )
        except GithubNotConfigured as exc:
            raise ServiceUnavailableError(str(exc)) from exc
        except GithubApiError as exc:
            raise UnprocessableError(
                "GitHub branch verification failed.",
                details={"status": exc.status_code, "reason": str(exc)[:300]},
            ) from exc

    def open_pull_request(
        self,
        actor: User,
        *,
        installation: GithubInstallation,
        repository: Repository,
        head_branch: str,
        base_branch: str,
        title: str,
        body: str,
        verify_branch: bool = True,
    ) -> dict[str, Any]:
        """Create a real PR. Callers must have already approved the patch."""
        if not settings.github_configured:
            raise ServiceUnavailableError(
                "GitHub App credentials are not configured.",
                details={"missing": settings.github_missing_settings},
            )
        if verify_branch and not self.branch_exists(
            installation=installation, repository=repository, branch=head_branch
        ):
            raise GithubBranchNotFound(
                f"Branch '{head_branch}' does not exist in {repository.full_name}."
            )
        try:
            return self.client.create_pull_request(
                installation.installation_id,
                owner=repository.owner,
                repo=repository.name,
                head=head_branch,
                base=base_branch,
                title=title,
                body=body,
            )
        except GithubNotConfigured as exc:
            raise ServiceUnavailableError(str(exc)) from exc
        except GithubApiError as exc:
            raise UnprocessableError(
                "GitHub rejected the pull request.",
                details={"status": exc.status_code, "reason": str(exc)[:300]},
            ) from exc


def _normalize_language(language: str) -> str:
    """Map GitHub's language names onto the scanner registry's languages."""
    mapping = {
        "typescript": "typescript",
        "tsx": "typescript",
        "javascript": "javascript",
        "jsx": "javascript",
        "vue": "javascript",
        "python": "python",
        "java": "java",
        "kotlin": "java",
    }
    return mapping.get(language, language)[:40]
