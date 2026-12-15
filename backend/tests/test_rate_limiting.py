"""Regression tests for audit finding F4 (shared rate limiting).

The backend is now pluggable: ``memory`` (default, per process) or ``redis``
(shared). A fake backend with a shared store emulates two processes pointing
at one Redis. Login limiting must stop brute force on one account without
locking out everyone behind the same address.
"""

from __future__ import annotations

import time

import pytest

from app.core.config import settings
from app.core.rate_limit import get_backend, limiter, set_backend


class SharedFakeBackend:
    """Sliding window over a plain dict; two instances share one store."""

    def __init__(self, store: dict[str, list[float]]) -> None:
        self._store = store

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        now = time.time()
        hits = [hit for hit in self._store.get(key, []) if hit > now - window_seconds]
        if len(hits) >= limit:
            retry_after = max(1, int(window_seconds - (now - hits[0])))
            self._store[key] = hits
            return False, retry_after
        hits.append(now)
        self._store[key] = hits
        return True, 0

    def reset(self, key: str) -> None:
        self._store.pop(key, None)


@pytest.fixture()
def shared_store() -> dict[str, list[float]]:
    store: dict[str, list[float]] = {}
    set_backend(SharedFakeBackend(store))
    yield store
    set_backend(None)


def test_memory_backend_is_the_default():
    assert settings.rate_limit_backend == "memory"
    assert get_backend() is limiter


def test_missing_redis_client_falls_back_to_memory(monkeypatch):
    """Selecting Redis without the client installed must degrade, not 500."""
    import app.core.rate_limit as rate_limit_module

    def _explode(url: str):
        raise ImportError("redis is not installed")

    monkeypatch.setattr(settings, "rate_limit_backend", "redis", raising=False)
    monkeypatch.setattr(settings, "redis_url", "redis://localhost:6379/0", raising=False)
    monkeypatch.setattr(rate_limit_module, "RedisBackend", _explode)
    set_backend(None)
    try:
        assert get_backend() is limiter
    finally:
        set_backend(None)


def test_counters_are_shared_between_backend_instances(shared_store):
    first = SharedFakeBackend(shared_store)
    second = SharedFakeBackend(shared_store)

    for _ in range(3):
        assert first.check("key", 3, 60) == (True, 0)

    allowed, retry_after = second.check("key", 3, 60)
    assert allowed is False
    assert retry_after >= 1


def test_login_brute_force_is_stopped_per_account(client, demo_accounts, shared_store):
    credentials = demo_accounts["viewer"]
    for _ in range(10):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": credentials["email"], "password": "WrongPassword1"},
        )
        assert response.status_code in (401, 429), response.text

    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": credentials["email"], "password": "WrongPassword1"},
    )
    assert blocked.status_code == 429, blocked.text
    assert blocked.json()["error"]["details"]["retry_after_seconds"] >= 1


def test_shared_ip_is_not_locked_out_by_one_account(client, demo_accounts, shared_store):
    """After the viewer account is limited, another account from the same
    address must still be able to sign in (shared-NAT requirement)."""
    viewer = demo_accounts["viewer"]
    for _ in range(10):
        client.post(
            "/api/v1/auth/login",
            json={"email": viewer["email"], "password": "WrongPassword1"},
        )

    admin = demo_accounts["admin"]
    working = client.post("/api/v1/auth/login", json=admin)
    assert working.status_code == 200, working.text


def test_coarse_ip_window_caps_the_flood(client, demo_accounts, shared_store):
    """Sixty attempts from one address are tolerated; the next is refused."""
    for index in range(60):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": f"flood-{index}@example.com", "password": "Whatever123"},
        )
        assert response.status_code == 401, (index, response.text)

    flooded = client.post(
        "/api/v1/auth/login",
        json={"email": "still-flooding@example.com", "password": "Whatever123"},
    )
    assert flooded.status_code == 429, flooded.text
    assert "address" in flooded.json()["error"]["message"].lower()
