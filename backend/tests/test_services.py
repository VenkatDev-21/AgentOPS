"""Service registry, dependency graph and health check API tests."""

from __future__ import annotations

from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "engineer") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _create_service(client, headers, name: str, **overrides) -> dict:
    payload = {"name": name, "environment": "production", **overrides}
    response = client.post("/api/v1/services", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_service_generates_slug_and_marks_simulation(client, demo_accounts):
    headers = _headers(client, demo_accounts)

    service = _create_service(client, headers, "Payments API")

    assert service["slug"] == "payments-api"
    assert service["status"] == "unknown"
    assert service["is_simulated"] is True  # no endpoint configured
    assert service["open_incident_count"] == 0


def test_duplicate_slug_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _create_service(client, headers, "Payments API")

    duplicate = client.post(
        "/api/v1/services",
        json={"name": "payments api"},
        headers=headers,
    )

    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "conflict"


def test_viewer_cannot_register_a_service(client, demo_accounts):
    headers = _headers(client, demo_accounts, role="viewer")

    response = client.post("/api/v1/services", json={"name": "Read Only"}, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


def test_dependency_cycle_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    gateway = _create_service(client, headers, "Gateway")
    api = _create_service(client, headers, "API")
    database = _create_service(client, headers, "Database")

    first = client.post(
        "/api/v1/services/dependencies",
        json={
            "upstream_service_id": gateway["id"],
            "downstream_service_id": api["id"],
            "dependency_type": "sync",
        },
        headers=headers,
    )
    assert first.status_code == 201, first.text
    assert first.json()["upstream"]["name"] == "Gateway"

    second = client.post(
        "/api/v1/services/dependencies",
        json={
            "upstream_service_id": api["id"],
            "downstream_service_id": database["id"],
            "dependency_type": "database",
        },
        headers=headers,
    )
    assert second.status_code == 201, second.text

    cycle = client.post(
        "/api/v1/services/dependencies",
        json={
            "upstream_service_id": database["id"],
            "downstream_service_id": gateway["id"],
            "dependency_type": "sync",
        },
        headers=headers,
    )
    assert cycle.status_code == 409
    assert "cycle" in cycle.json()["error"]["message"].lower()


def test_self_dependency_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    service = _create_service(client, headers, "Solo")

    response = client.post(
        "/api/v1/services/dependencies",
        json={
            "upstream_service_id": service["id"],
            "downstream_service_id": service["id"],
        },
        headers=headers,
    )

    assert response.status_code == 422


def test_graph_and_impact_analysis(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    gateway = _create_service(client, headers, "Gateway")
    api = _create_service(client, headers, "API")
    worker = _create_service(client, headers, "Worker")
    database = _create_service(client, headers, "Database")
    for upstream, downstream in (
        (gateway, api),
        (worker, api),
        (api, database),
    ):
        created = client.post(
            "/api/v1/services/dependencies",
            json={
                "upstream_service_id": upstream["id"],
                "downstream_service_id": downstream["id"],
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text

    graph = client.get("/api/v1/services/graph", headers=headers)
    assert graph.status_code == 200, graph.text
    body = graph.json()
    assert len(body["nodes"]) == 4
    assert len(body["edges"]) == 3
    assert body["cycles"] == []

    impact = client.get(f"/api/v1/services/{database['id']}/impact", headers=headers)
    assert impact.status_code == 200, impact.text
    result = impact.json()
    assert result["service"]["name"] == "Database"
    assert {item["name"] for item in result["dependents"]} == {"API", "Gateway", "Worker"}
    assert result["dependent_hops"][api["id"]] == 1
    assert result["dependency_hops"] == {}


def test_simulated_health_check_updates_service_status(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    service = _create_service(client, headers, "Search")

    check = client.post(
        f"/api/v1/services/{service['id']}/health-check", headers=headers
    )

    assert check.status_code == 200, check.text
    body = check.json()
    assert body["simulated"] is True
    assert body["status"] in {"operational", "degraded", "down"}
    assert body["latency_ms"] is not None

    refreshed = client.get(f"/api/v1/services/{service['id']}", headers=headers).json()
    assert refreshed["status"] == body["status"]
    assert refreshed["last_health_check_at"] is not None


def test_only_admin_can_delete_a_service(client, demo_accounts):
    engineer_headers = _headers(client, demo_accounts, role="engineer")
    service = _create_service(client, engineer_headers, "Legacy")

    forbidden = client.delete(
        f"/api/v1/services/{service['id']}", headers=engineer_headers
    )
    assert forbidden.status_code == 403

    admin_headers = _headers(client, demo_accounts, role="admin")
    removed = client.delete(f"/api/v1/services/{service['id']}", headers=admin_headers)
    assert removed.status_code == 204

    missing = client.get(f"/api/v1/services/{service['id']}", headers=admin_headers)
    assert missing.status_code == 404


def test_endpoint_outside_allowlist_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)

    response = client.post(
        "/api/v1/services",
        json={"name": "External", "endpoint": "http://metadata.internal/latest/meta-data"},
        headers=headers,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unprocessable"
