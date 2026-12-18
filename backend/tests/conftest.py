"""Shared pytest fixtures.

The environment is configured *before* importing the application so that the
settings singleton, engine and security layer all use the test database and a
test-only secret. Tests never touch the developer's SQLite file and never call
a real LLM provider.
"""

from __future__ import annotations

import os

os.environ["APP_ENV"] = "test"
os.environ["DEBUG"] = "false"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "test-secret-key-only-for-pytest-0123456789"
os.environ["LLM_PROVIDER"] = "mock"
os.environ["LLM_API_KEY"] = ""

from collections.abc import Iterator  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.rate_limit import limiter  # noqa: E402
from app.db.models import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed.demo import DEMO_USERS, seed_identity  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database() -> Iterator[None]:
    """Every test starts from an empty schema and a fresh rate limiter."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    limiter._hits.clear()
    yield


@pytest.fixture
def db() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client() -> Iterator[TestClient]:
    # ``with`` triggers the lifespan: schema init + identity bootstrap.
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def demo_accounts(db: Session) -> dict[str, dict[str, str]]:
    """Create the demo admin and developer accounts and return their credentials."""
    seed_identity(db)
    return {
        demo.role: {"email": demo.email, "password": demo.password} for demo in DEMO_USERS
    }


def login(client: TestClient, email: str, password: str) -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
