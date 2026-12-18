"""Shared offline GitHub helpers for Phase 2 tests.

Nothing here makes a network call: every GitHub App client is an in-memory
fake and settings are patched per test. RSA keys are generated locally only to
satisfy the private-key validity check.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from functools import lru_cache

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import settings
from app.core.security import hash_password
from app.db.models.code import GithubInstallation, Repository
from app.db.models.enums import RepositoryStatus
from app.db.models.identity import Organization, Role, User


@lru_cache(maxsize=1)
def github_private_key_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


def configure_github(
    monkeypatch,
    *,
    configured: bool = True,
    webhook_secret: str | None = "whsec_test_only",
    slug: str | None = "agentops-test",
) -> None:
    monkeypatch.setattr(
        settings, "github_app_id", "12345" if configured else None, raising=False
    )
    monkeypatch.setattr(
        settings,
        "github_app_private_key",
        github_private_key_pem() if configured else None,
        raising=False,
    )
    monkeypatch.setattr(
        settings,
        "github_webhook_secret",
        webhook_secret if configured else webhook_secret,
        raising=False,
    )
    monkeypatch.setattr(
        settings, "github_app_slug", slug if configured else None, raising=False
    )
    monkeypatch.setattr(
        settings, "github_api_base", "https://api.github.test", raising=False
    )


def configure_sandbox(
    monkeypatch,
    *,
    enabled: bool = True,
    url: str | None = "https://sandbox.test",
    token: str | None = "runner-test-token",
) -> None:
    monkeypatch.setattr(settings, "sandbox_execution_enabled", enabled, raising=False)
    monkeypatch.setattr(settings, "sandbox_runner_url", url, raising=False)
    monkeypatch.setattr(settings, "sandbox_runner_token", token, raising=False)


def signed_webhook(
    payload: dict, secret: str = "whsec_test_only"
) -> tuple[bytes, str]:
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(
        secret.encode(), body, hashlib.sha256
    ).hexdigest()
    return body, signature


def admin_user(db, demo_accounts) -> User:
    return db.query(User).filter_by(email=demo_accounts["admin"]["email"]).one()


def engineer_user(db, demo_accounts) -> User:
    return db.query(User).filter_by(email=demo_accounts["engineer"]["email"]).one()


def create_other_org_user(db) -> User:
    organization = Organization(
        name="Other Org", slug=f"other-{uuid.uuid4().hex[:8]}"
    )
    db.add(organization)
    db.flush()
    admin_role = db.query(Role).filter_by(name="admin").one_or_none()
    user = User(
        organization_id=organization.id,
        email=f"admin@{organization.slug}.test",
        full_name="Other Admin",
        password_hash=hash_password("Other@12345"),
        is_active=True,
        roles=[admin_role] if admin_role is not None else [],
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def seed_installation(
    db,
    *,
    organization_id,
    number: int = 193141957,
    status: str = "active",
    account_login: str = "acme",
) -> GithubInstallation:
    installation = GithubInstallation(
        organization_id=organization_id,
        installation_id=number,
        account_login=account_login,
        account_type="Organization",
        status=status,
    )
    db.add(installation)
    db.commit()
    db.refresh(installation)
    return installation


def seed_repository(
    db,
    *,
    organization_id,
    full_name: str = "acme/payments-api",
    installation_uuid=None,
    github_repo_id: int | None = 1001,
    status: str = RepositoryStatus.ACTIVE,
    scan_enabled: bool = True,
    default_branch: str = "main",
    language: str = "python",
) -> Repository:
    owner, _, name = full_name.partition("/")
    repository = Repository(
        organization_id=organization_id,
        full_name=full_name.lower(),
        owner=owner,
        name=name or full_name,
        default_branch=default_branch,
        language=language,
        installation_id=installation_uuid,
        github_repo_id=github_repo_id,
        status=status,
        scan_enabled=scan_enabled,
        is_demo=False,
    )
    db.add(repository)
    db.commit()
    db.refresh(repository)
    return repository


def remote_repo(
    repo_id: int, full_name: str, **overrides
) -> dict:
    owner, name = full_name.split("/", 1)
    data = {
        "id": repo_id,
        "full_name": full_name,
        "name": name,
        "owner": {"login": owner},
        "default_branch": "main",
        "private": True,
        "language": "Python",
        "html_url": f"https://github.com/{full_name}",
        "clone_url": f"https://github.com/{full_name}.git",
        "description": f"{full_name} repository",
        "archived": False,
    }
    data.update(overrides)
    return data


class FakeGithubClient:
    """Offline stand-in mirroring the methods GitHubService calls."""

    def __init__(
        self,
        repositories: list[dict] | None = None,
        *,
        installation_error=None,
        list_error=None,
    ) -> None:
        self.repositories = list(repositories or [])
        self.installation_error = installation_error
        self.list_error = list_error
        self.list_calls: list[int] = []
        self.branch_calls: list[dict] = []
        self.pr_calls: list[dict] = []
        self.branch_exists_result = True
        self.branch_exists_error = None
        self.create_pr_result = {
            "number": 42,
            "html_url": "https://github.com/acme/payments-api/pull/42",
            "url": "https://api.github.test/repos/acme/payments-api/pulls/42",
            "node_id": "PR_node_42",
        }
        self.create_pr_error = None

    def get_installation(self, installation_id: int) -> dict:
        if self.installation_error is not None:
            raise self.installation_error
        return {
            "id": installation_id,
            "account": {"login": "acme", "type": "Organization"},
            "repository_selection": "selected",
            "permissions": {},
            "events": [],
        }

    def list_repositories(self, installation_id: int) -> list[dict]:
        self.list_calls.append(installation_id)
        if self.list_error is not None:
            raise self.list_error
        return list(self.repositories)

    def branch_exists(
        self, installation_id: int, *, owner: str, repo: str, branch: str
    ) -> bool:
        self.branch_calls.append(
            {
                "installation_id": installation_id,
                "owner": owner,
                "repo": repo,
                "branch": branch,
            }
        )
        if self.branch_exists_error is not None:
            raise self.branch_exists_error
        return self.branch_exists_result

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
    ) -> dict:
        self.pr_calls.append(
            {
                "installation_id": installation_id,
                "owner": owner,
                "repo": repo,
                "head": head,
                "base": base,
                "title": title,
                "body": body,
            }
        )
        if self.create_pr_error is not None:
            raise self.create_pr_error
        return dict(self.create_pr_result)
