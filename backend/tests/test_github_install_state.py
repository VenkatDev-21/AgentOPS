"""GitHub installation state security (audit finding F2).

Covers: signed one-time installation state bound to user + organization,
tamper refusal, expiry, supersession, fail-closed consumption in the callback
and the cross-organization installation-claiming guard.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import settings
from app.core.errors import AuthenticationError, ConflictError
from app.core.security import hash_password
from app.core.timeutils import utcnow
from app.db.models.code import GithubInstallation, GithubInstallState
from app.db.models.identity import Organization, User
from app.services.github_service import (
    GithubService,
    build_install_state,
    decode_install_state,
)
from tests.conftest import login


def _admin(db, demo_accounts) -> User:
    return db.query(User).filter_by(email=demo_accounts["admin"]["email"]).one()


def _pending_state(db, admin: User) -> GithubInstallState:
    return (
        db.query(GithubInstallState)
        .filter_by(user_id=admin.id, consumed_at=None)
        .one()
    )


def test_state_is_signed_bound_and_single_use(demo_accounts, db):
    admin = _admin(db, demo_accounts)
    state = build_install_state(db, admin)

    user_id, organization_id = decode_install_state(db, state)
    assert user_id == admin.id
    assert organization_id == admin.organization_id

    with pytest.raises(AuthenticationError) as exc:
        decode_install_state(db, state)
    assert "already been used" in str(exc.value)


def test_state_rejects_tampered_and_mismatched_tokens(demo_accounts, db):
    admin = _admin(db, demo_accounts)
    state = build_install_state(db, admin)

    # Any modification breaks the signature.
    with pytest.raises(AuthenticationError):
        decode_install_state(db, state + "x")

    # Re-signing with the same jti but another organization is refused: the
    # JWT must match the persisted row's user and organization.
    row = _pending_state(db, admin)
    forged = jwt.encode(
        {
            "sub": str(admin.id),
            "org_id": str(uuid.uuid4()),
            "jti": row.jti,
            "type": "github_install",
            "iat": utcnow(),
            "exp": utcnow() + timedelta(minutes=5),
        },
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(AuthenticationError) as exc:
        decode_install_state(db, forged)
    assert "does not match" in str(exc.value)

    # A token without a persisted jti (the pre-F2 shape) cannot pass either.
    legacy = jwt.encode(
        {
            "sub": str(admin.id),
            "org_id": str(admin.organization_id),
            "type": "github_install",
            "iat": utcnow(),
            "exp": utcnow() + timedelta(minutes=5),
        },
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(AuthenticationError) as exc:
        decode_install_state(db, legacy)
    assert "revoked" in str(exc.value)


def test_state_expires_even_while_the_jwt_is_still_valid(demo_accounts, db):
    admin = _admin(db, demo_accounts)
    state = build_install_state(db, admin)
    row = _pending_state(db, admin)
    row.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()

    with pytest.raises(AuthenticationError) as exc:
        decode_install_state(db, state)
    assert "expired" in str(exc.value)


def test_minting_a_new_state_revokes_the_pending_one(demo_accounts, db):
    admin = _admin(db, demo_accounts)
    first = build_install_state(db, admin)
    second = build_install_state(db, admin)
    assert first != second

    with pytest.raises(AuthenticationError) as exc:
        decode_install_state(db, first)
    assert "revoked" in str(exc.value)

    user_id, _ = decode_install_state(db, second)
    assert user_id == admin.id


def test_callback_consumes_state_even_when_connection_fails(client, demo_accounts, db):
    """Fail closed: a burned state is never reusable, whatever happens next."""
    admin = _admin(db, demo_accounts)
    state = build_install_state(db, admin)

    first = client.get(
        f"/api/v1/code/github/callback?installation_id=1&state={state}",
        follow_redirects=False,
    )
    assert first.status_code == 303
    assert "github=error" in first.headers["location"]

    row = db.query(GithubInstallState).filter_by(user_id=admin.id).one()
    assert row.consumed_at is not None

    replay = client.get(
        f"/api/v1/code/github/callback?installation_id=1&state={state}",
        follow_redirects=False,
    )
    assert replay.status_code == 303
    assert "reason=invalid_state" in replay.headers["location"]


def test_callback_rejects_missing_and_garbage_state(client, demo_accounts, db):
    missing = client.get(
        "/api/v1/code/github/callback?installation_id=1", follow_redirects=False
    )
    assert missing.status_code == 303
    assert "reason=missing_state" in missing.headers["location"]

    garbage = client.get(
        "/api/v1/code/github/callback?installation_id=1&state=not-a-jwt",
        follow_redirects=False,
    )
    assert garbage.status_code == 303
    assert "reason=invalid_state" in garbage.headers["location"]


def test_installation_cannot_be_claimed_by_two_organizations(demo_accounts, db, monkeypatch):
    class FakeClient:
        def get_installation(self, installation_id: int) -> dict:
            return {
                "id": installation_id,
                "account": {"login": "octo-org", "type": "Organization"},
                "repository_selection": "all",
                "permissions": {},
                "events": [],
            }

    monkeypatch.setattr(settings, "github_app_id", "123", raising=False)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        settings,
        "github_app_private_key",
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8"),
        raising=False,
    )
    monkeypatch.setattr(settings, "github_webhook_secret", "whsec", raising=False)

    admin = _admin(db, demo_accounts)
    other_org = Organization(name="Other Co", slug="other-co")
    db.add(other_org)
    db.flush()
    other_user = User(
        organization_id=other_org.id,
        email="admin@other.test",
        full_name="Other Admin",
        password_hash=hash_password("StrongPass123"),
        is_active=True,
        roles=[],
    )
    db.add(other_user)
    db.add(
        GithubInstallation(
            organization_id=admin.organization_id,
            installation_id=555,
            account_login="octo-org",
            account_type="Organization",
        )
    )
    db.commit()

    service = GithubService(db, client=FakeClient())

    # Another organization may not attach an installation that is already
    # claimed, no matter what installation id it presents.
    with pytest.raises(ConflictError):
        service.connect_installation(other_user, 555)

    # The owning organization can still reconnect its own installation, and a
    # genuinely new installation is attachable by anyone who owns it.
    reconnected = service.connect_installation(admin, 555)
    assert reconnected.installation_id == 555
    assert reconnected.status == "active"

    fresh = service.connect_installation(other_user, 556)
    assert fresh.installation_id == 556
    assert fresh.status == "active"


def test_login_endpoint_still_works_after_github_changes(demo_accounts, client):
    tokens = login(client, **demo_accounts["admin"])
    assert tokens["user"]["roles"] == ["admin"]
