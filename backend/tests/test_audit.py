"""Audit Center: append-only trail, live filters and model usage accounting."""

from __future__ import annotations

from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _create_incident(client, headers) -> dict:
    response = client.post(
        "/api/v1/incidents",
        json={
            "title": "Elevated latency on search",
            "description": "p95 latency on the search endpoint doubled after a config push.",
            "severity": "medium",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_audit_trail_is_admin_only(client, demo_accounts):
    engineer = _headers(client, demo_accounts, "engineer")
    _create_incident(client, engineer)

    for role in ("engineer", "viewer"):
        headers = _headers(client, demo_accounts, role)
        for path in ("/api/v1/audit", "/api/v1/audit/summary", "/api/v1/audit/usage"):
            response = client.get(path, headers=headers)
            assert response.status_code == 403, f"{role} {path}: {response.text}"


def test_admin_reads_the_trail_with_filters(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _create_incident(client, headers)

    listing = client.get("/api/v1/audit", headers=headers)
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["total"] >= 1
    actions = {item["action"] for item in body["items"]}
    assert "incident.created" in actions
    created = next(item for item in body["items"] if item["action"] == "incident.created")
    assert created["entity_type"] == "incident"
    assert created["entity_id"] == incident["id"]
    assert created["actor_label"]

    filtered = client.get("/api/v1/audit?action=incident.created", headers=headers)
    assert filtered.status_code == 200, filtered.text
    assert {item["action"] for item in filtered.json()["items"]} == {"incident.created"}

    by_entity = client.get("/api/v1/audit?entity_type=incident", headers=headers)
    assert by_entity.status_code == 200, by_entity.text
    assert by_entity.json()["total"] >= 1

    searched = client.get("/api/v1/audit?q=elevated", headers=headers)
    assert searched.status_code == 200, searched.text
    assert searched.json()["total"] == 0, "descriptions must not leak incident titles"


def test_audit_summary_reports_volume_and_actions(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _create_incident(client, headers)

    response = client.get("/api/v1/audit/summary", headers=headers)

    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["total_events"] >= 1
    assert summary["top_actions"], "top actions must be aggregated"
    counted = {entry["action"]: entry["count"] for entry in summary["top_actions"]}
    assert counted.get("incident.created", 0) >= 1
    assert "incident.created" in summary["available_actions"]
    assert sum(counted.values()) <= summary["total_events"]


def test_usage_summary_covers_the_agent_run(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    engineer = _headers(client, demo_accounts, "engineer")

    incident = _create_incident(client, engineer)
    started = client.post(
        "/api/v1/investigations",
        json={"incident_id": incident["id"]},
        headers=engineer,
    )
    assert started.status_code == 201, started.text
    run = started.json()
    assert run["total_prompt_tokens"] + run["total_completion_tokens"] > 0, (
        "mock agents still account for tokens"
    )

    usage = client.get("/api/v1/audit/usage", headers=headers)
    assert usage.status_code == 200, usage.text
    records = usage.json()
    assert records["total"] >= 1
    record = records["items"][0]
    assert record["provider"] == "mock"
    assert record["total_tokens"] == record["prompt_tokens"] + record["completion_tokens"]

    summary = client.get("/api/v1/audit/usage/summary", headers=headers)
    assert summary.status_code == 200, summary.text
    totals = summary.json()
    assert totals["calls"] >= 1
    assert totals["total_tokens"] >= 1
    assert totals["failures"] == 0
    assert totals["by_agent"], "per-agent breakdown must be present"
    assert {row["agent_name"] for row in totals["by_agent"]} >= {"intake"}
    assert totals["average_latency_ms"] >= 0

    filtered = client.get("/api/v1/audit/usage?agent_name=intake", headers=headers)
    assert filtered.status_code == 200, filtered.text
    assert {item["agent_name"] for item in filtered.json()["items"]} == {"intake"}
