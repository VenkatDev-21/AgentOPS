"""End-to-end agent workflow: investigate, approve, execute, verify.

The LLM provider is ``mock`` in tests (see ``conftest``), so every agent replays
the deterministic payload it derived from real database evidence. This is the
honest offline path: the orchestration, persistence and approval gate are all
exercised for real.
"""

from __future__ import annotations

from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "engineer") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _create_incident(client, headers, service_id: str | None = None, **overrides) -> dict:
    payload = {
        "title": "Checkout error rate above threshold",
        "description": "5xx responses on checkout climbed to 12% after the 14:20 deploy.",
        "severity": "high",
        **overrides,
    }
    if service_id is not None:
        payload["service_id"] = service_id
    response = client.post("/api/v1/incidents", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _create_service(client, headers) -> dict:
    response = client.post(
        "/api/v1/services",
        json={
            "name": "checkout-api",
            "environment": "production",
            "team": "payments",
            "description": "Checkout API",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload_logs(client, headers) -> None:
    log_content = "\n".join(
        [
            "[checkout-api] ERROR connection pool exhausted waiting for a connection",
            "[checkout-api] ERROR connection pool exhausted waiting for a connection",
            "[checkout-api] CRITICAL upstream timeout calling payments-gateway",
            "[checkout-api] WARNING retry budget exhausted for /v1/charge",
        ]
    )
    uploaded = client.post(
        "/api/v1/logs/upload",
        files={"file": ("checkout.log", log_content.encode("utf-8"), "text/plain")},
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text


def _scenario(client, headers) -> dict:
    """A service with logs and an incident bound to it."""
    service = _create_service(client, headers)
    _upload_logs(client, headers)
    return _create_incident(client, headers, service_id=service["id"])


def _start(client, headers, incident: dict) -> dict:
    response = client.post(
        "/api/v1/investigations",
        json={"incident_id": incident["id"]},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _pending(client, headers, incident_id: str) -> list[dict]:
    response = client.get(
        f"/api/v1/approvals?status=pending&incident_id={incident_id}",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_catalog_lists_seven_agents(client, demo_accounts):
    headers = _headers(client, demo_accounts)

    response = client.get("/api/v1/investigations/catalog", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert [agent["name"] for agent in body["agents"]] == [
        "intake",
        "investigation",
        "root_cause",
        "remediation_planner",
        "action",
        "verification",
        "reporting",
    ]
    assert body["provider"]["provider"] == "mock"
    assert body["provider"]["live"] is False


def test_investigation_pauses_at_the_approval_gate(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _scenario(client, headers)

    run = _start(client, headers, incident)

    assert run["status"] == "waiting_approval", run
    assert [step["agent_name"] for step in run["steps"]] == [
        "intake",
        "investigation",
        "root_cause",
        "remediation_planner",
    ]
    assert all(step["status"] == "completed" for step in run["steps"])
    assert run["evidence"], "agents must record traceable evidence"
    assert run["plan_id"] is not None

    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=headers).json()
    assert detail["status"] == "awaiting_approval"
    assert detail["root_cause_summary"], "root cause must be written to the incident"

    plan = client.get(f"/api/v1/remediation/plans/{run['plan_id']}", headers=headers)
    assert plan.status_code == 200, plan.text
    plan_body = plan.json()
    assert plan_body["status"] == "pending_approval"
    assert plan_body["actions"], "the planner must propose at least one action"
    assert all(
        action["action_type"]
        in {
            "restart_service",
            "drain_connection_pool",
            "rollback_deployment",
            "scale_replicas",
            "clear_cache",
            "toggle_feature_flag",
            "raise_rate_limit",
        }
        for action in plan_body["actions"]
    )


def test_approval_resumes_execution_and_resolves_the_incident(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _scenario(client, headers)
    run = _start(client, headers, incident)

    approvals = _pending(client, headers, incident["id"])
    assert approvals, "the gate must create pending approvals"

    last = None
    for approval in approvals:
        last = client.post(
            f"/api/v1/approvals/{approval['id']}/decide",
            json={"decision": "approved", "comment": "Low risk, go ahead."},
            headers=headers,
        )
        assert last.status_code == 200, last.text

    assert last is not None
    body = last.json()
    assert body["pending_approvals"] == 0
    assert body["resumed_run_id"] == run["id"]

    resumed = client.get(f"/api/v1/investigations/{run['id']}", headers=headers).json()
    assert resumed["status"] == "completed", resumed
    assert resumed["resume_count"] == 1
    assert [step["agent_name"] for step in resumed["steps"]][-3:] == [
        "action",
        "verification",
        "reporting",
    ]
    assert resumed["report_id"] is not None

    executions = client.get(
        f"/api/v1/remediation/executions?incident_id={incident['id']}", headers=headers
    )
    assert executions.status_code == 200, executions.text
    assert executions.json()["total"] >= 1
    execution = executions.json()["items"][0]
    assert execution["is_simulated"] is True
    assert execution["status"] in {"succeeded", "failed"}

    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=headers).json()
    assert detail["status"] in {"resolved", "verifying"}
    assert any(
        entry["event_type"] == "action_executed" for entry in detail["timeline"]
    ), "execution must appear on the timeline"


def test_rejection_returns_the_incident_to_investigation(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _scenario(client, headers)
    run = _start(client, headers, incident)

    approvals = _pending(client, headers, incident["id"])
    for approval in approvals:
        response = client.post(
            f"/api/v1/approvals/{approval['id']}/decide",
            json={"decision": "rejected", "comment": "Not during peak traffic."},
            headers=headers,
        )
        assert response.status_code == 200, response.text

    plan = client.get(f"/api/v1/remediation/plans/{run['plan_id']}", headers=headers).json()
    assert plan["status"] == "rejected"

    resumed = client.get(f"/api/v1/investigations/{run['id']}", headers=headers).json()
    assert resumed["status"] == "completed"
    assert resumed["verification_outcome"] in {"not_recovered", "inconclusive"}

    executions = client.get(
        f"/api/v1/remediation/executions?incident_id={incident['id']}", headers=headers
    ).json()
    assert executions["total"] == 0


def test_viewer_cannot_decide_an_approval(client, demo_accounts):
    engineer = _headers(client, demo_accounts)
    incident = _scenario(client, engineer)
    _start(client, engineer, incident)
    approvals = _pending(client, engineer, incident["id"])
    assert approvals

    viewer = _headers(client, demo_accounts, role="viewer")
    response = client.post(
        f"/api/v1/approvals/{approvals[0]['id']}/decide",
        json={"decision": "approved"},
        headers=viewer,
    )

    assert response.status_code == 403


def test_a_decided_approval_cannot_be_decided_twice(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _scenario(client, headers)
    _start(client, headers, incident)
    approvals = _pending(client, headers, incident["id"])

    first = client.post(
        f"/api/v1/approvals/{approvals[0]['id']}/decide",
        json={"decision": "approved", "auto_resume": False},
        headers=headers,
    )
    assert first.status_code == 200, first.text

    second = client.post(
        f"/api/v1/approvals/{approvals[0]['id']}/decide",
        json={"decision": "rejected", "auto_resume": False},
        headers=headers,
    )
    assert second.status_code == 409


def test_action_cannot_execute_before_approval(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _scenario(client, headers)
    run = _start(client, headers, incident)
    plan = client.get(f"/api/v1/remediation/plans/{run['plan_id']}", headers=headers).json()

    action = next(item for item in plan["actions"] if item["requires_approval"])
    response = client.post(
        f"/api/v1/remediation/plans/{plan['id']}/actions/{action['id']}/execute",
        headers=headers,
    )

    assert response.status_code == 409
    assert "approve" in response.json()["error"]["message"].lower()


def test_duplicate_run_is_rejected_while_waiting(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _scenario(client, headers)
    _start(client, headers, incident)

    second = client.post(
        "/api/v1/investigations",
        json={"incident_id": incident["id"]},
        headers=headers,
    )

    assert second.status_code == 409
    assert "already active" in second.json()["error"]["message"].lower()
