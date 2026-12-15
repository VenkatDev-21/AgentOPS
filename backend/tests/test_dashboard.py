"""Dashboard aggregation tests."""

from __future__ import annotations

from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "engineer") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _create_incident(client, headers, **overrides):
    payload = {
        "title": overrides.pop("title", "Checkout latency spike"),
        "description": "p99 latency above 4s for 10 minutes",
        "severity": overrides.pop("severity", "high"),
        "source": "manual",
        **overrides,
    }
    response = client.post("/api/v1/incidents", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_summary_reflects_real_data(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _create_incident(client, headers)
    client.post(
        f"/api/v1/incidents/{incident['id']}/acknowledge",
        json={"comment": "on it"},
        headers=headers,
    )

    response = client.get("/api/v1/dashboard/summary", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["active_incidents"] == 1
    assert body["critical_active_incidents"] == 0
    assert body["incidents_created"] >= 1
    assert body["mtta_minutes"] is not None
    assert body["mtta_minutes"] >= 0
    assert body["deltas"]["incidents_created"] == 100.0
    assert body["service_health"]["unknown"] == 0


def test_summary_is_viewer_readable(client, demo_accounts):
    headers = _headers(client, demo_accounts, "viewer")
    response = client.get("/api/v1/dashboard/summary", headers=headers)
    assert response.status_code == 200


def test_trend_returns_one_point_per_day(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _create_incident(client, headers)

    response = client.get("/api/v1/dashboard/trend?days=7", headers=headers)
    assert response.status_code == 200
    points = response.json()["points"]
    assert len(points) == 7
    assert sum(point["created"] for point in points) >= 1
    # The newest point is today, so the incident must appear there.
    assert points[-1]["created"] >= 1
    assert points[-1]["severity_weight"] >= 2


def test_breakdowns_cover_every_enum_value(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _create_incident(client, headers, severity="critical")

    body = client.get("/api/v1/dashboard/breakdowns", headers=headers).json()
    severity = {item["key"]: item["count"] for item in body["severity"]}
    assert set(severity) == {"critical", "high", "medium", "low", "info"}
    assert severity["critical"] == 1
    assert {item["key"] for item in body["log_levels"]} == {
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    }


def test_agent_performance_is_empty_but_well_formed(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    body = client.get("/api/v1/dashboard/agents", headers=headers).json()
    assert body["runs"] == 0
    assert body["rows"] == []
    assert body["estimated_cost_usd"] == 0.0


def test_log_overview_counts_uploaded_events(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    content = (
        # No timestamps: the parser stamps each line with ingestion time, which
        # keeps this assertion inside the dashboard's rolling window.
        "INFO [checkout] service started\n"
        "ERROR [checkout] payment gateway timeout\n"
        "CRITICAL [checkout] database unavailable\n"
    )
    upload = client.post(
        "/api/v1/logs/upload",
        files={"file": ("checkout.log", content.encode(), "text/plain")},
        headers=headers,
    )
    assert upload.status_code == 201, upload.text

    body = client.get("/api/v1/dashboard/logs?hours=720", headers=headers).json()
    assert body["total_events"] >= 3
    assert body["error_events"] >= 2
    top = {item["key"]: item["count"] for item in body["top_error_services"]}
    assert top.get("checkout") == 2
