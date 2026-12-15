"""UI/API contract smoke test.

Every read endpoint the React client calls is exercised here for each role. The
point is not to re-test business rules (the feature tests do that) but to fail
loudly if a route is renamed, moved behind a stricter role, or changes its
envelope shape — the three ways a typed frontend silently breaks in production.

Page endpoints are asserted on the shared envelope keys because ``Page.build`` is
the only pagination contract: ``items``, ``total``, ``page``, ``page_size``,
``pages``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.seed.demo import DEMO_USERS
from tests.conftest import auth_header, login

PAGE_KEYS = {"items", "total", "page", "page_size", "pages"}

# path -> envelope the client expects ("page", "object" or "list")
UI_READ_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("/api/v1/auth/me", "object"),
    ("/api/v1/auth/config", "object"),
    ("/api/v1/dashboard/summary?window_days=7", "object"),
    ("/api/v1/dashboard/trend?days=14", "object"),
    ("/api/v1/dashboard/breakdowns?days=30", "object"),
    ("/api/v1/dashboard/agents?days=30", "object"),
    ("/api/v1/dashboard/logs?hours=24", "object"),
    ("/api/v1/incidents?page=1&page_size=20", "page"),
    ("/api/v1/services?page=1&page_size=100", "page"),
    ("/api/v1/services/graph", "object"),
    ("/api/v1/services/dependencies", "list"),
    ("/api/v1/logs/sources?page=1&page_size=20", "page"),
    ("/api/v1/logs/events?page=1&page_size=20", "page"),
    ("/api/v1/logs/stats", "object"),
    ("/api/v1/logs/services", "list"),
    ("/api/v1/knowledge/stats", "object"),
    ("/api/v1/knowledge/documents?page=1&page_size=20", "page"),
    ("/api/v1/investigations/catalog", "object"),
    ("/api/v1/investigations?page=1&page_size=20", "page"),
    ("/api/v1/approvals/queue", "object"),
    ("/api/v1/approvals?page=1&page_size=20", "page"),
    ("/api/v1/remediation/plans?page=1&page_size=20", "page"),
    ("/api/v1/remediation/executions?page=1&page_size=20", "page"),
    ("/api/v1/reports?page=1&page_size=20", "page"),
)

# Readable by engineer and admin only.
OPERATOR_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("/api/v1/users/assignable", "list"),
)

ADMIN_ONLY_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("/api/v1/audit?page=1&page_size=20", "page"),
    ("/api/v1/audit/summary", "object"),
    ("/api/v1/audit/usage?page=1&page_size=20", "page"),
    ("/api/v1/audit/usage/summary", "object"),
    # The directory backs the admin-only Users screen; viewers must not enumerate it.
    ("/api/v1/users?page=1&page_size=20", "page"),
)


def _assert_envelope(response, kind: str, path: str) -> None:
    assert response.status_code == 200, f"{path} -> {response.status_code}: {response.text}"
    body = response.json()
    if kind == "page":
        assert isinstance(body, dict), f"{path} should be a page object"
        assert PAGE_KEYS <= set(body), f"{path} page envelope changed: {sorted(body)}"
        assert isinstance(body["items"], list), f"{path} items must be a list"
        assert isinstance(body["total"], int), f"{path} total must be an int"
    elif kind == "list":
        assert isinstance(body, list), f"{path} should be a JSON array"
    else:
        assert isinstance(body, dict), f"{path} should be a JSON object"


@pytest.mark.parametrize("role", [demo.role for demo in DEMO_USERS])
def test_every_read_endpoint_used_by_the_ui(
    client: TestClient, demo_accounts: dict[str, dict[str, str]], role: str
) -> None:
    token = login(client, **demo_accounts[role])["access_token"]

    for path, kind in UI_READ_ENDPOINTS:
        response = client.get(path, headers=auth_header(token))
        _assert_envelope(response, kind, f"{role} {path}")


def test_assignment_directory_is_operator_only(
    client: TestClient, demo_accounts: dict[str, dict[str, str]]
) -> None:
    viewer = login(client, **demo_accounts["viewer"])["access_token"]
    for path, _ in OPERATOR_ENDPOINTS:
        assert client.get(path, headers=auth_header(viewer)).status_code == 403, path

    for role in ("engineer", "admin"):
        token = login(client, **demo_accounts[role])["access_token"]
        for path, kind in OPERATOR_ENDPOINTS:
            _assert_envelope(client.get(path, headers=auth_header(token)), kind, f"{role} {path}")


def test_audit_endpoints_are_admin_only(
    client: TestClient, demo_accounts: dict[str, dict[str, str]]
) -> None:
    admin = login(client, **demo_accounts["admin"])["access_token"]
    for path, kind in ADMIN_ONLY_ENDPOINTS:
        _assert_envelope(client.get(path, headers=auth_header(admin)), kind, f"admin {path}")

    for role in ("engineer", "viewer"):
        token = login(client, **demo_accounts[role])["access_token"]
        for path, _ in ADMIN_ONLY_ENDPOINTS:
            response = client.get(path, headers=auth_header(token))
            assert response.status_code == 403, f"{role} must be refused {path}"


def test_unauthenticated_reads_are_rejected(client: TestClient) -> None:
    # ``/auth/config`` is deliberately public; everything else needs a token.
    for path in (
        "/api/v1/auth/me",
        "/api/v1/dashboard/summary",
        "/api/v1/incidents",
        "/api/v1/services",
        "/api/v1/reports",
        "/api/v1/audit",
    ):
        assert client.get(path).status_code == 401, path


def test_error_envelope_matches_what_the_client_parses(
    client: TestClient, demo_accounts: dict[str, dict[str, str]]
) -> None:
    """The frontend reads ``error.code``, ``message``, ``details`` and ``request_id``."""
    response = client.get("/api/v1/incidents/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 401  # anonymous callers never learn whether it exists

    token = login(client, **demo_accounts["engineer"])["access_token"]
    response = client.get(
        "/api/v1/incidents/00000000-0000-0000-0000-000000000000",
        headers=auth_header(token),
    )
    assert response.status_code == 404
    error = response.json()["error"]
    assert set(error) >= {"code", "message", "details", "request_id"}
    assert error["code"] == "not_found"
    assert error["request_id"]
