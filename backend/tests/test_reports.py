"""Reports: generation from persisted facts, listing and file exports.

The workflow is driven end to end over HTTP so the report is built from data the
agents actually wrote: run checkpoint, plan, executions, timeline and evidence.
"""

from __future__ import annotations

from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "engineer") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _scenario(client, headers) -> dict:
    service = client.post(
        "/api/v1/services",
        json={
            "name": "checkout-api",
            "environment": "production",
            "team": "payments",
            "description": "Checkout API",
        },
        headers=headers,
    )
    assert service.status_code == 201, service.text

    logs = "\n".join(
        [
            "[checkout-api] ERROR connection pool exhausted waiting for a connection",
            "[checkout-api] ERROR connection pool exhausted waiting for a connection",
            "[checkout-api] CRITICAL upstream timeout calling payments-gateway",
        ]
    )
    uploaded = client.post(
        "/api/v1/logs/upload",
        files={"file": ("checkout.log", logs.encode("utf-8"), "text/plain")},
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text

    incident = client.post(
        "/api/v1/incidents",
        json={
            "title": "Checkout error rate above threshold",
            "description": "5xx responses on checkout climbed to 12% after the 14:20 deploy.",
            "severity": "high",
            "service_id": service.json()["id"],
        },
        headers=headers,
    )
    assert incident.status_code == 201, incident.text
    return incident.json()


def _run_and_approve(client, headers, incident: dict) -> dict:
    started = client.post(
        "/api/v1/investigations",
        json={"incident_id": incident["id"]},
        headers=headers,
    )
    assert started.status_code == 201, started.text
    run = started.json()
    assert run["status"] == "waiting_approval", run

    approvals = client.get(
        f"/api/v1/approvals?status=pending&incident_id={incident['id']}",
        headers=headers,
    )
    assert approvals.status_code == 200, approvals.text
    items = approvals.json()["items"]
    assert items, "the gate must create pending approvals"

    for approval in items:
        decided = client.post(
            f"/api/v1/approvals/{approval['id']}/decide",
            json={"decision": "approved", "comment": "Approved for the drill."},
            headers=headers,
        )
        assert decided.status_code == 200, decided.text

    finished = client.get(f"/api/v1/investigations/{run['id']}", headers=headers)
    assert finished.status_code == 200, finished.text
    return finished.json()


def _reportable(client, headers) -> tuple[dict, dict]:
    """An incident whose agents ran to completion and which is now resolved."""
    incident = _scenario(client, headers)
    run = _run_and_approve(client, headers, incident)

    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=headers).json()
    if detail["status"] == "verifying":
        resolved = client.post(
            f"/api/v1/incidents/{incident['id']}/resolve",
            json={"resolution_note": "Error rate back under 1% after the simulated action."},
            headers=headers,
        )
        assert resolved.status_code == 200, resolved.text
    return incident, run


def test_agent_run_persists_a_post_incident_report(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident, run = _reportable(client, headers)

    listing = client.get(f"/api/v1/reports?incident_id={incident['id']}", headers=headers)
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["total"] == 1, body
    summary = body["items"][0]
    assert summary["report_type"] == "post_incident"
    assert summary["status"] == "generated"
    assert summary["generated_by_agent"] == "reporting"
    assert summary["agent_run_id"] == run["id"]

    detail = client.get(f"/api/v1/reports/{summary['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    report = detail.json()
    assert report["version"] == 1
    assert report["content"]["reference"] == incident["reference"]
    assert report["content"]["simulated"] is True
    assert report["content"]["executive_summary"]
    assert report["content"]["timeline"], "the timeline section must be populated"
    assert report["content_markdown"].startswith("# Post-incident report")
    assert "## Verification" in report["content_markdown"]

    latest = client.get(f"/api/v1/reports/latest?incident_id={incident['id']}", headers=headers)
    assert latest.status_code == 200, latest.text
    assert latest.json()["id"] == summary["id"]


def test_generate_endpoint_adds_a_new_version(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident, _ = _reportable(client, headers)

    generated = client.post(
        "/api/v1/reports",
        json={"incident_id": incident["id"], "title": "Checkout outage review"},
        headers=headers,
    )
    assert generated.status_code == 201, generated.text
    report = generated.json()
    assert report["version"] == 2
    assert report["title"] == "Checkout outage review"
    assert report["generated_by_id"] is not None

    listing = client.get(f"/api/v1/reports?incident_id={incident['id']}", headers=headers).json()
    assert listing["total"] == 2
    assert [item["version"] for item in listing["items"]] == [2, 1]

    timeline = client.get(f"/api/v1/incidents/{incident['id']}/timeline", headers=headers).json()
    assert any(entry["event_type"] == "report_generated" for entry in timeline)


def test_download_serves_markdown_csv_and_pdf(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident, _ = _reportable(client, headers)
    report_id = client.get(
        f"/api/v1/reports?incident_id={incident['id']}", headers=headers
    ).json()["items"][0]["id"]

    markdown = client.get(f"/api/v1/reports/{report_id}/download?format=md", headers=headers)
    assert markdown.status_code == 200, markdown.text
    assert markdown.headers["content-type"].startswith("text/markdown")
    assert ".md" in markdown.headers["content-disposition"]
    assert b"## Executive summary" in markdown.content

    csv_file = client.get(f"/api/v1/reports/{report_id}/download?format=csv", headers=headers)
    assert csv_file.status_code == 200, csv_file.text
    assert csv_file.headers["content-type"].startswith("text/csv")
    text = csv_file.content.decode("utf-8-sig")
    assert text.splitlines()[0] == "section,field,value"
    assert "verification,outcome" in text

    pdf = client.get(f"/api/v1/reports/{report_id}/download?format=pdf", headers=headers)
    assert pdf.status_code == 200, pdf.text
    assert pdf.headers["content-type"] == "application/pdf"
    assert ".pdf" in pdf.headers["content-disposition"]
    assert pdf.content.startswith(b"%PDF")
    assert len(pdf.content) > 1500, "the PDF must contain the rendered report body"


def test_generate_requires_a_terminal_incident(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident = _scenario(client, headers)

    response = client.post(
        "/api/v1/reports", json={"incident_id": incident["id"]}, headers=headers
    )

    assert response.status_code == 409, response.text
    assert "resolved" in response.json()["error"]["message"]


def test_viewer_can_read_but_not_generate(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident, _ = _reportable(client, headers)

    viewer = _headers(client, demo_accounts, "viewer")
    listed = client.get("/api/v1/reports", headers=viewer)
    assert listed.status_code == 200, listed.text

    denied = client.post(
        "/api/v1/reports", json={"incident_id": incident["id"]}, headers=viewer
    )
    assert denied.status_code == 403, denied.text


def test_unknown_format_and_unknown_report_are_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    incident, _ = _reportable(client, headers)
    report_id = client.get(
        f"/api/v1/reports?incident_id={incident['id']}", headers=headers
    ).json()["items"][0]["id"]

    bad_format = client.get(
        f"/api/v1/reports/{report_id}/download?format=xml", headers=headers
    )
    assert bad_format.status_code == 422, bad_format.text

    missing = client.get(
        "/api/v1/reports/00000000-0000-0000-0000-000000000000", headers=headers
    )
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "not_found"
