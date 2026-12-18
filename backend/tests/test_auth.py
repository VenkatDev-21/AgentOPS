"""Authentication and authorization tests."""

from __future__ import annotations

from app.core.config import settings
from tests.conftest import auth_header, login


def test_register_returns_token_and_profile(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "New.Engineer@Example.com",
            "full_name": "New Engineer",
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["access_token"]
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "new.engineer@example.com"
    assert body["user"]["roles"] == ["engineer"]


def test_register_requires_an_invitation_in_production(client, monkeypatch):
    """An anonymous signup must not become an engineer on a live deployment."""
    monkeypatch.setattr(settings, "app_env", "production")
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "open-signup@example.com",
            "full_name": "Open Signup",
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "service_unavailable"


def test_register_can_be_reopened_by_the_operator(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "allow_public_registration", True)
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "opted-in@example.com",
            "full_name": "Opted In",
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201, response.text


def test_register_rejects_weak_password(client):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "weak@example.com", "full_name": "Weak User", "password": "password"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_register_rejects_duplicate_email(client):
    payload = {
        "email": "duplicate@example.com",
        "full_name": "First User",
        "password": "StrongPass123",
    }
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    duplicate = client.post("/api/v1/auth/register", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "conflict"


def test_login_and_me(client, demo_accounts):
    tokens = login(client, **demo_accounts["admin"])
    assert tokens["user"]["roles"] == ["admin"]

    me = client.get("/api/v1/auth/me", headers=auth_header(tokens["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == "admin@agentops.dev"


def test_login_with_wrong_password_then_lockout(client, demo_accounts):
    credentials = demo_accounts["engineer"]
    for _ in range(5):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": credentials["email"], "password": "WrongPassword1"},
        )
        assert response.status_code == 401

    locked = client.post("/api/v1/auth/login", json=credentials)
    assert locked.status_code == 401
    assert "locked" in locked.json()["error"]["message"].lower()


def test_login_unknown_email_is_generic(client):
    response = client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": "Whatever123"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Invalid email or password."


def test_me_requires_token(client):
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_failed"


def test_invalid_token_is_rejected(client):
    response = client.get("/api/v1/auth/me", headers=auth_header("not-a-real-token"))
    assert response.status_code == 401


def test_logout_revokes_existing_tokens(client, demo_accounts):
    tokens = login(client, **demo_accounts["engineer"])
    headers = auth_header(tokens["access_token"])

    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 200

    after = client.get("/api/v1/auth/me", headers=headers)
    assert after.status_code == 401
    assert "revoked" in after.json()["error"]["message"].lower()

    # A new login still works.
    fresh = login(client, **demo_accounts["engineer"])
    assert client.get("/api/v1/auth/me", headers=auth_header(fresh["access_token"])).status_code == 200


def test_engineer_cannot_change_roles(client, demo_accounts):
    engineer = login(client, **demo_accounts["engineer"])
    admin = login(client, **demo_accounts["admin"])

    users = client.get("/api/v1/users", headers=auth_header(admin["access_token"]))
    assert users.status_code == 200
    target_id = users.json()["items"][0]["id"]

    response = client.patch(
        f"/api/v1/users/{target_id}/role",
        json={"role": "admin"},
        headers=auth_header(engineer["access_token"]),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


def test_admin_changes_role_and_guards_last_admin(client, demo_accounts):
    admin = login(client, **demo_accounts["admin"])
    admin_headers = auth_header(admin["access_token"])

    users = client.get("/api/v1/users", headers=admin_headers).json()["items"]
    admin_id = next(u["id"] for u in users if u["email"] == demo_accounts["admin"]["email"])
    engineer_id = next(u["id"] for u in users if u["email"] == demo_accounts["engineer"]["email"])

    promoted = client.patch(
        f"/api/v1/users/{engineer_id}/role", json={"role": "admin"}, headers=admin_headers
    )
    assert promoted.status_code == 200
    assert promoted.json()["roles"] == ["admin"]

    # Demoting yourself is refused.
    self_demote = client.patch(
        f"/api/v1/users/{admin_id}/role", json={"role": "engineer"}, headers=admin_headers
    )
    assert self_demote.status_code == 409


def test_admin_creates_teammate_accounts(client, demo_accounts):
    admin = login(client, **demo_accounts["admin"])
    headers = auth_header(admin["access_token"])

    created = client.post(
        "/api/v1/users",
        json={
            "email": "second.engineer@agentops.dev",
            "full_name": "Second Engineer",
            "password": "Engineer@12345",
            "role": "engineer",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["roles"] == ["engineer"]

    duplicate = client.post(
        "/api/v1/users",
        json={
            "email": "second.engineer@agentops.dev",
            "full_name": "Second Engineer",
            "password": "Engineer@12345",
            "role": "engineer",
        },
        headers=headers,
    )
    assert duplicate.status_code == 409

    # The new account can sign in immediately.
    signed_in = login(client, "second.engineer@agentops.dev", "Engineer@12345")
    assert signed_in["user"]["roles"] == ["engineer"]


def test_engineer_cannot_create_accounts(client, demo_accounts):
    payload = {
        "email": "sneaky@agentops.dev",
        "full_name": "Sneaky User",
        "password": "Engineer@12345",
        "role": "admin",
    }
    tokens = login(client, **demo_accounts["engineer"])
    response = client.post(
        "/api/v1/users", json=payload, headers=auth_header(tokens["access_token"])
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


def test_user_list_filters(client, demo_accounts):
    admin = login(client, **demo_accounts["admin"])
    headers = auth_header(admin["access_token"])

    engineers = client.get("/api/v1/users?role=engineer", headers=headers)
    assert engineers.status_code == 200
    assert all("engineer" in user["roles"] for user in engineers.json()["items"])

    search = client.get("/api/v1/users?q=priya", headers=headers)
    assert search.json()["total"] == 1


def test_auth_config_publishes_the_enforced_password_minimum(client):
    from app.core.security import MIN_PASSWORD_LENGTH

    response = client.get("/api/v1/auth/config")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["password_min_length"] == MIN_PASSWORD_LENGTH
    assert body["password_min_length"] == 10


def test_password_change_returns_fresh_token_and_failed_change_keeps_session(
    client, demo_accounts
):
    tokens = login(client, **demo_accounts["engineer"])
    old_headers = auth_header(tokens["access_token"])
    current_password = demo_accounts["engineer"]["password"]

    # One character short of the advertised minimum: refused, and the existing
    # session remains usable after the failure.
    rejected = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": current_password, "new_password": "Abcdefg12"},
        headers=old_headers,
    )
    assert rejected.status_code == 422, rejected.text
    assert client.get("/api/v1/auth/me", headers=old_headers).status_code == 200

    changed = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": current_password, "new_password": "Abcdefgh12"},
        headers=old_headers,
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["access_token"] != tokens["access_token"]
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == demo_accounts["engineer"]["email"]
    assert body["organization"]["slug"] == "agentops"

    # Older tokens are revoked; the fresh token keeps the user signed in.
    assert client.get("/api/v1/auth/me", headers=old_headers).status_code == 401
    new_headers = auth_header(body["access_token"])
    assert client.get("/api/v1/auth/me", headers=new_headers).status_code == 200
