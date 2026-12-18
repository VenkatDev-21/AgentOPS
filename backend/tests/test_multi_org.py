"""Multi-organization authentication (audit finding F3).

Covers: org-aware login, ambiguous-account refusal, per-organization
credentials, self-serve provisioning (gated) and the single-use invitation
flow including reuse, e-mail mismatch and revocation.
"""

from __future__ import annotations

from datetime import timedelta

from tests.conftest import auth_header, login

PROVISION_PASSWORD = "Orbit-Bravo-9x"


def _provision_second_org(client, token: str, name: str = "Northwind Robotics") -> dict:
    response = client.post(
        "/api/v1/organizations",
        json={"name": name, "password": PROVISION_PASSWORD},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_ambiguous_login_requires_organization(client, demo_accounts, db, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "organization_provisioning_enabled", True)
    admin = login(client, **demo_accounts["admin"])
    provisioned = _provision_second_org(client, admin["access_token"])
    slug_b = provisioned["organization"]["slug"]
    assert slug_b == "northwind-robotics"

    # The email now exists in two organizations; a bare login must refuse to
    # guess and must list the slugs the client can offer (never silent).
    ambiguous = client.post(
        "/api/v1/auth/login",
        json={"email": demo_accounts["admin"]["email"], "password": demo_accounts["admin"]["password"]},
    )
    assert ambiguous.status_code == 409, ambiguous.text
    options = ambiguous.json()["error"]["details"]["organizations"]
    assert {item["slug"] for item in options} == {"agentops", slug_b}

    # An explicit organization resolves the ambiguity.
    org_b = client.post(
        "/api/v1/auth/login",
        json={
            "email": demo_accounts["admin"]["email"],
            "password": PROVISION_PASSWORD,
            "organization": slug_b,
        },
    )
    assert org_b.status_code == 200, org_b.text
    assert org_b.json()["organization"]["slug"] == slug_b
    assert org_b.json()["user"]["roles"] == ["admin"]

    org_a = client.post(
        "/api/v1/auth/login",
        json={
            "email": demo_accounts["admin"]["email"],
            "password": demo_accounts["admin"]["password"],
            "organization": "agentops",
        },
    )
    assert org_a.status_code == 200, org_a.text
    assert org_a.json()["organization"]["slug"] == "agentops"

    # An unknown organization slug must not reveal whether the account exists.
    unknown = client.post(
        "/api/v1/auth/login",
        json={
            "email": demo_accounts["admin"]["email"],
            "password": demo_accounts["admin"]["password"],
            "organization": "does-not-exist",
        },
    )
    assert unknown.status_code == 401
    assert unknown.json()["error"]["message"] == "Invalid email or password."


def test_credentials_are_per_organization(client, demo_accounts, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "organization_provisioning_enabled", True)
    admin = login(client, **demo_accounts["admin"])
    slug_b = _provision_second_org(client, admin["access_token"])["organization"]["slug"]

    # The same person holds two accounts; each password only opens its own.
    wrong_b = client.post(
        "/api/v1/auth/login",
        json={
            "email": demo_accounts["admin"]["email"],
            "password": demo_accounts["admin"]["password"],
            "organization": slug_b,
        },
    )
    assert wrong_b.status_code == 401

    wrong_a = client.post(
        "/api/v1/auth/login",
        json={
            "email": demo_accounts["admin"]["email"],
            "password": PROVISION_PASSWORD,
            "organization": "agentops",
        },
    )
    assert wrong_a.status_code == 401


def test_single_org_login_still_works_and_reports_organization(client, demo_accounts):
    tokens = login(client, **demo_accounts["engineer"])
    assert tokens["organization"]["slug"] == "agentops"
    assert tokens["user"]["roles"] == ["engineer"]


def test_provisioning_is_disabled_by_default(client, demo_accounts):
    admin = login(client, **demo_accounts["admin"])
    response = client.post(
        "/api/v1/organizations",
        json={"name": "Blocked Co", "password": PROVISION_PASSWORD},
        headers=auth_header(admin["access_token"]),
    )
    assert response.status_code == 503, response.text


def test_invite_flow_grants_invited_role(client, demo_accounts, db):
    admin = login(client, **demo_accounts["admin"])
    headers = auth_header(admin["access_token"])

    # Inviting is administrator-only.
    engineer = login(client, **demo_accounts["engineer"])
    forbidden = client.post(
        "/api/v1/organizations/invites",
        json={"email": "someone@example.com", "role": "engineer"},
        headers=auth_header(engineer["access_token"]),
    )
    assert forbidden.status_code == 403

    created = client.post(
        "/api/v1/organizations/invites",
        json={"email": "Newbie@Example.com", "role": "admin"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    invite = created.json()
    assert invite["token"]
    assert invite["email"] == "newbie@example.com"
    assert invite["role"] == "admin"

    # A second active invitation for the same e-mail is refused.
    duplicate = client.post(
        "/api/v1/organizations/invites",
        json={"email": "newbie@example.com", "role": "admin"},
        headers=headers,
    )
    assert duplicate.status_code == 409

    # The pending listing never contains the secret token.
    listed = client.get("/api/v1/organizations/invites", headers=headers)
    assert listed.status_code == 200
    pending = listed.json()
    assert len(pending) == 1
    assert "token" not in pending[0]

    # Redemption: the invited e-mail joins with the invited role.
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": "newbie@example.com",
            "full_name": "Invited Admin",
            "password": "StrongPass123",
            "invite_token": invite["token"],
        },
    )
    assert registered.status_code == 201, registered.text
    body = registered.json()
    assert body["user"]["roles"] == ["admin"]
    assert body["organization"]["slug"] == "agentops"

    # The new member can actually use the account.
    me = client.get("/api/v1/auth/me", headers=auth_header(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == "newbie@example.com"

    # The invite is consumed, so it disappears from the pending list.
    after = client.get("/api/v1/organizations/invites", headers=headers)
    assert after.status_code == 200
    assert after.json() == []


def test_invite_token_is_single_use(client, demo_accounts):
    admin = login(client, **demo_accounts["admin"])
    created = client.post(
        "/api/v1/organizations/invites",
        json={"email": "once@example.com", "role": "engineer"},
        headers=auth_header(admin["access_token"]),
    )
    token = created.json()["token"]
    payload = {
        "email": "once@example.com",
        "full_name": "Once Only",
        "password": "StrongPass123",
        "invite_token": token,
    }
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201

    replay = client.post(
        "/api/v1/auth/register",
        json={**payload, "full_name": "Second Attempt"},
    )
    assert replay.status_code == 401
    assert "already been used" in replay.json()["error"]["message"]


def test_invite_binds_the_exact_email(client, demo_accounts):
    admin = login(client, **demo_accounts["admin"])
    created = client.post(
        "/api/v1/organizations/invites",
        json={"email": "expected@example.com", "role": "engineer"},
        headers=auth_header(admin["access_token"]),
    )
    token = created.json()["token"]
    mismatch = client.post(
        "/api/v1/auth/register",
        json={
            "email": "someone-else@example.com",
            "full_name": "Wrong Person",
            "password": "StrongPass123",
            "invite_token": token,
        },
    )
    assert mismatch.status_code == 401
    assert "different email" in mismatch.json()["error"]["message"]


def test_revoked_invite_rejected(client, demo_accounts):
    admin = login(client, **demo_accounts["admin"])
    headers = auth_header(admin["access_token"])
    created = client.post(
        "/api/v1/organizations/invites",
        json={"email": "revoked@example.com", "role": "engineer"},
        headers=headers,
    )
    invite_id = created.json()["id"]
    token = created.json()["token"]

    assert client.delete(f"/api/v1/organizations/invites/{invite_id}", headers=headers).status_code == 204
    assert (
        client.delete(f"/api/v1/organizations/invites/{invite_id}", headers=headers).status_code == 404
    )

    replay = client.post(
        "/api/v1/auth/register",
        json={
            "email": "revoked@example.com",
            "full_name": "Too Late",
            "password": "StrongPass123",
            "invite_token": token,
        },
    )
    assert replay.status_code == 401
    assert "revoked" in replay.json()["error"]["message"]


def test_expired_invite_rejected(client, demo_accounts, db):
    from app.core.timeutils import utcnow
    from app.db.models.identity import OrganizationInvite

    admin = login(client, **demo_accounts["admin"])
    created = client.post(
        "/api/v1/organizations/invites",
        json={"email": "stale@example.com", "role": "engineer"},
        headers=auth_header(admin["access_token"]),
    )
    token = created.json()["token"]

    invite = db.query(OrganizationInvite).filter_by(email="stale@example.com").one()
    invite.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()

    replay = client.post(
        "/api/v1/auth/register",
        json={
            "email": "stale@example.com",
            "full_name": "Too Late",
            "password": "StrongPass123",
            "invite_token": token,
        },
    )
    assert replay.status_code == 401
