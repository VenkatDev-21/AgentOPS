"""Deployment hardening for managed platforms (Render and comparable hosts).

Three assumptions that hold under Docker Compose do not hold on a managed
platform: it hands out ``postgresql://`` URLs (which SQLAlchemy maps to
psycopg2, a driver this image does not install), it assigns the listening port
through ``PORT``, and it offers no shell for the documented first-admin
sequence. Each is covered here because a regression only surfaces after a real
deployment.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.requests import Request

from app.core.config import Settings, settings
from app.core.rate_limit import client_ip
from app.core.security import hash_password, verify_password
from app.db.models.audit import AuditEvent
from app.db.models.identity import User
from app.services.audit_service import record_audit
from app.services.organization_service import bootstrap_first_admin, bootstrap_identity

BACKEND_ROOT = Path(__file__).resolve().parents[1]

ADMIN_EMAIL = "bootstrap-admin@example.com"
ADMIN_PASSWORD = "Bootstrap-Admin-2026"


# ------------------------------------------------------------- database URL
@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "postgres://user:pass@dpg-host:5432/agentops",
            "postgresql+psycopg://user:pass@dpg-host:5432/agentops",
        ),
        (
            "postgresql://user:pass@dpg-host/agentops?sslmode=require",
            "postgresql+psycopg://user:pass@dpg-host/agentops?sslmode=require",
        ),
        ("postgresql+psycopg://user:pass@host/db", "postgresql+psycopg://user:pass@host/db"),
        ("sqlite:////app/agentops.db", "sqlite:////app/agentops.db"),
    ],
)
def test_bare_postgres_url_is_routed_at_psycopg3(url: str, expected: str) -> None:
    """Render's connectionString must work without hand-editing by the operator."""
    assert Settings(database_url=url).database_url == expected


# --------------------------------------------------------------- client address
def _request(forwarded: str | None, peer: str = "10.0.0.5") -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if forwarded is not None:
        headers.append((b"x-forwarded-for", forwarded.encode()))
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": headers,
            "client": (peer, 4444),
        }
    )


def test_last_forwarded_hop_wins_by_default(monkeypatch) -> None:
    """A client-supplied prefix must not be able to rotate the limiter identity."""
    monkeypatch.setattr(settings, "client_ip_hop", "last", raising=False)
    assert client_ip(_request("203.0.113.9, 198.51.100.7")) == "198.51.100.7"


def test_first_hop_is_available_for_overwriting_proxies(monkeypatch) -> None:
    monkeypatch.setattr(settings, "client_ip_hop", "first", raising=False)
    assert client_ip(_request("203.0.113.9, 198.51.100.7")) == "203.0.113.9"


def test_unparsable_forwarded_header_falls_back_to_the_peer() -> None:
    assert client_ip(_request("not-an-ip, also-not-an-ip")) == "10.0.0.5"


def test_missing_header_uses_the_transport_peer() -> None:
    assert client_ip(_request(None, peer="192.0.2.44")) == "192.0.2.44"


def test_audit_rows_record_the_same_address_as_the_limiter(db) -> None:
    event = record_audit(
        db,
        action="test.client_ip",
        request=_request("203.0.113.9, 198.51.100.7"),
    )
    db.commit()

    assert event.ip_address == "198.51.100.7"


# ------------------------------------------------------------- first admin
@pytest.fixture()
def bootstrap_settings(monkeypatch) -> Settings:
    monkeypatch.setattr(settings, "bootstrap_admin_email", ADMIN_EMAIL, raising=False)
    monkeypatch.setattr(settings, "bootstrap_admin_password", ADMIN_PASSWORD, raising=False)
    return settings


def test_bootstrap_creates_the_first_administrator(db, bootstrap_settings) -> None:
    admin = bootstrap_first_admin(db)

    assert admin is not None
    assert admin.email == ADMIN_EMAIL
    assert admin.role_names == {"admin"}
    assert verify_password(ADMIN_PASSWORD, admin.password_hash)

    event = db.execute(
        select(AuditEvent).where(AuditEvent.action == "auth.admin_bootstrapped")
    ).scalar_one()
    assert event.actor_type == "system"
    # The secret itself must never reach the audit trail.
    assert ADMIN_PASSWORD not in str(event.data)


def test_bootstrap_runs_only_once(db, bootstrap_settings) -> None:
    assert bootstrap_first_admin(db) is not None

    assert bootstrap_first_admin(db) is None
    assert len(db.execute(select(User)).scalars().all()) == 1


def test_bootstrap_never_adds_accounts_to_a_populated_database(
    db, bootstrap_settings
) -> None:
    organization = bootstrap_identity(db)
    db.add(
        User(
            organization_id=organization.id,
            email="existing@example.com",
            full_name="Existing User",
            password_hash=hash_password("Existing-Pass-1"),
            is_active=True,
        )
    )
    db.commit()

    assert bootstrap_first_admin(db) is None
    assert set(db.execute(select(User.email)).scalars().all()) == {"existing@example.com"}


def test_weak_bootstrap_password_refuses_to_boot(db, monkeypatch) -> None:
    monkeypatch.setattr(settings, "bootstrap_admin_email", ADMIN_EMAIL, raising=False)
    monkeypatch.setattr(settings, "bootstrap_admin_password", "short", raising=False)

    with pytest.raises(RuntimeError, match="BOOTSTRAP_ADMIN_PASSWORD"):
        bootstrap_first_admin(db)

    assert db.execute(select(User)).first() is None


def test_bootstrap_is_skipped_unless_both_values_are_set(db, monkeypatch) -> None:
    monkeypatch.setattr(settings, "bootstrap_admin_email", ADMIN_EMAIL, raising=False)
    monkeypatch.setattr(settings, "bootstrap_admin_password", None, raising=False)

    assert bootstrap_first_admin(db) is None
    assert db.execute(select(User)).first() is None


# ------------------------------------------------------------------ container
def test_entrypoint_respects_the_platform_port() -> None:
    script = (BACKEND_ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")

    assert '--port "${PORT:-8000}"' in script


def test_healthcheck_probe_follows_the_platform_port() -> None:
    dockerfile = (BACKEND_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "os.environ.get('PORT','8000')" in dockerfile
