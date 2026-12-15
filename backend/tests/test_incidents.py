"""Incident lifecycle, timeline, authorization and alert ingestion tests."""

from __future__ import annotations

from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "engineer") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _me(client, headers) -> dict:
    response = client.get("/api/v1/auth/me", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _create_incident(client, headers, **overrides) -> dict:
    payload = {
        "title": "Checkout latency spike",
        "description": "p99 latency exceeded 2s for ten minutes.",
        "severity": "high",
        **overrides,
    }
    response = client.post("/api/v1/incidents", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_incident_generates_reference_and_timeline(client, demo_accounts):
    headers = _headers(client, demo_accounts)

    incident = _create_incident(client, headers)
    second = _create_incident(client, headers, title="Second incident title")

    assert incident["reference"].startswith("INC-")
    assert incident["reference"].endswith("-0001")
    assert second["reference"].endswith("-0002")
    assert incident["status"] == "open"
    assert incident["created_by"]["email"] == "engineer@agentops.dev"
    assert [entry["event_type"] for entry in incident["timeline"]] == ["created"]


def test_full_lifecycle_through_to_closed(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _create_incident(client, headers)
    base = f"/api/v1/incidents/{incident['id']}"

    acknowledged = client.post(f"{base}/acknowledge", headers=headers)
    assert acknowledged.status_code == 200, acknowledged.text
    assert acknowledged.json()["status"] == "acknowledged"
    assert acknowledged.json()["acknowledged_at"] is not None

    investigating = client.post(f"{base}/investigate", headers=headers)
    assert investigating.status_code == 200, investigating.text
    assert investigating.json()["status"] == "investigating"

    resolved = client.post(
        f"{base}/resolve",
        json={"resolution_note": "Scaled out the worker pool.", "confirmed_root_cause": "Pool exhaustion"},
        headers=headers,
    )
    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert body["status"] == "resolved"
    assert body["resolved_at"] is not None
    assert body["root_cause_summary"] == "Pool exhaustion"

    closed = client.post(f"{base}/close", headers=headers)
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    assert closed.json()["closed_at"] is not None

    event_types = [entry["event_type"] for entry in closed.json()["timeline"]]
    assert event_types[0] == "created"
    assert event_types.count("status_changed") == 4


def test_illegal_transition_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _create_incident(client, headers)

    response = client.patch(
        f"/api/v1/incidents/{incident['id']}",
        json={"status": "verifying"},
        headers=headers,
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "conflict"
    assert "open" in error["message"]
    assert "allowed" in error["details"]


def test_close_requires_a_resolved_incident(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _create_incident(client, headers)

    response = client.post(f"/api/v1/incidents/{incident['id']}/close", headers=headers)

    assert response.status_code == 409


def test_reopen_clears_terminal_timestamps(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _create_incident(client, headers)
    base = f"/api/v1/incidents/{incident['id']}"
    client.post(f"{base}/resolve", json={"resolution_note": "Done"}, headers=headers)
    client.post(f"{base}/close", headers=headers)

    reopened = client.post(f"{base}/reopen", json={"reason": "Error rate climbing again"}, headers=headers)

    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["status"] == "open"
    assert body["resolved_at"] is None
    assert body["closed_at"] is None
    assert "Error rate climbing again" in body["timeline"][-1]["message"]


def test_viewer_is_read_only(client, demo_accounts):
    engineer_headers = _headers(client, demo_accounts)
    incident = _create_incident(client, engineer_headers)
    viewer_headers = _headers(client, demo_accounts, role="viewer")

    listed = client.get("/api/v1/incidents", headers=viewer_headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    forbidden = client.post(
        f"/api/v1/incidents/{incident['id']}/notes",
        json={"message": "Trying to write"},
        headers=viewer_headers,
    )
    assert forbidden.status_code == 403


def test_notes_are_appended_with_author(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _create_incident(client, headers)

    response = client.post(
        f"/api/v1/incidents/{incident['id']}/notes",
        json={"message": "Rolled back the last deploy"},
        headers=headers,
    )

    assert response.status_code == 201, response.text
    note = response.json()
    assert note["event_type"] == "note_added"
    assert note["actor"]["email"] == "engineer@agentops.dev"

    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=headers).json()
    assert detail["timeline"][-1]["message"] == "Rolled back the last deploy"


def test_assignment_records_assignee(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    engineer = _me(client, headers)

    incident = _create_incident(client, headers, assigned_to_id=engineer["id"])

    assert incident["assigned_to"]["id"] == engineer["id"]
    assert incident["assigned_to"]["email"] == engineer["email"]


def test_priority_sort_puts_critical_first(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _create_incident(client, headers, title="Low priority cleanup", severity="low")
    _create_incident(client, headers, title="Critical outage", severity="critical")

    listing = client.get("/api/v1/incidents?sort=priority", headers=headers)

    assert listing.status_code == 200, listing.text
    severities = [item["severity"] for item in listing.json()["items"]]
    assert severities == ["critical", "low"]


def test_incident_filters(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _create_incident(client, headers, severity="high")
    _create_incident(client, headers, title="Medium one", severity="medium")

    filtered = client.get("/api/v1/incidents?severity=medium&status=open", headers=headers)

    assert filtered.status_code == 200, filtered.text
    body = filtered.json()
    assert body["total"] == 1
    assert body["items"][0]["title"] == "Medium one"


def test_alert_ingestion_is_deduplicated_and_can_be_resolved(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _create_incident(client, headers)
    payload = {
        "name": "HighErrorRate",
        "description": "5xx rate above 5%",
        "severity": "critical",
        "source": "prometheus",
        "incident_id": incident["id"],
    }

    first = client.post("/api/v1/alerts", json=payload, headers=headers)
    assert first.status_code == 201, first.text
    duplicate = client.post("/api/v1/alerts", json=payload, headers=headers)

    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == first.json()["id"]
    listing = client.get("/api/v1/alerts", headers=headers).json()
    assert listing["total"] == 1

    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=headers).json()
    assert any(entry["event_type"] == "alert_linked" for entry in detail["timeline"])

    resolved = client.patch(
        f"/api/v1/alerts/{first.json()['id']}",
        json={"status": "resolved"},
        headers=headers,
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["resolved_at"] is not None


def test_future_detection_time_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)

    response = client.post(
        "/api/v1/incidents",
        json={
            "title": "Time traveller",
            "detected_at": "2999-01-01T00:00:00Z",
        },
        headers=headers,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
