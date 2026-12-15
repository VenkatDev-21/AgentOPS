"""Log ingestion, redaction and search tests."""

from __future__ import annotations

from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "engineer") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _upload(client, headers, filename: str, content: str, content_type: str = "text/plain"):
    return client.post(
        "/api/v1/logs/upload",
        files={"file": (filename, content.encode("utf-8"), content_type)},
        headers=headers,
    )


def test_redaction_removes_credentials():
    from app.core.redaction import redact

    result = redact(
        "login failed password=SuperSecret1 token=abc123456789 "
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payloadpart.signaturepart"
    )

    assert "SuperSecret1" not in result.text
    assert result.counts.get("credential", 0) >= 1
    assert result.total >= 2


def test_text_log_upload_parses_and_redacts(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    content = (
        "2026-11-30 10:00:00 INFO service=payments-api request accepted\n"
        "2026-11-30 10:00:01 ERROR service=payments-api password=hunter2 connection refused\n"
        "2026-11-30 10:00:02 WARNING service=payments-api retry scheduled\n"
    )

    response = _upload(client, headers, "payments.log", content)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source"]["parsed_count"] == 3
    assert body["source"]["status"] == "parsed"
    assert body["redaction_counts"]["credential"] >= 1

    events = client.get("/api/v1/logs/events?order=asc", headers=headers).json()
    assert events["total"] == 3
    levels = [item["level"] for item in events["items"]]
    assert levels == ["INFO", "ERROR", "WARNING"]
    assert "[REDACTED:credential]" in events["items"][1]["message"]
    assert events["items"][0]["service_name"] == "payments-api"


def test_json_log_upload_maps_common_fields(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    content = (
        '[{"timestamp": "2026-11-30T09:15:00Z", "level": "error", "message": "db timeout",'
        ' "service": "orders-api", "trace_id": "trace-1", "host": "node-7"},'
        ' {"timestamp": "2026-11-30T09:15:01Z", "severity": "info", "msg": "recovered"}]'
    )

    response = _upload(client, headers, "events.json", content, "application/json")

    assert response.status_code == 201, response.text
    assert response.json()["source"]["parsed_count"] == 2

    events = client.get(
        "/api/v1/logs/events?q=timeout&order=asc", headers=headers
    ).json()
    assert events["total"] == 1
    event = events["items"][0]
    assert event["service_name"] == "orders-api"
    assert event["correlation_id"] == "trace-1"
    assert event["level"] == "ERROR"


def test_csv_log_upload(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    content = (
        "timestamp,level,service,message\n"
        "2026-11-30T08:00:00Z,INFO,search-api,index refreshed\n"
        "2026-11-30T08:00:05Z,ERROR,search-api,shard unavailable\n"
    )

    response = _upload(client, headers, "search.csv", content, "text/csv")

    assert response.status_code == 201, response.text
    assert response.json()["source"]["parsed_count"] == 2
    stats = client.get("/api/v1/logs/stats", headers=headers).json()
    assert stats["total_events"] == 2
    assert stats["by_level"]["ERROR"] == 1


def test_unsupported_extension_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)

    response = _upload(client, headers, "payload.exe", "binary-ish")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unprocessable"


def test_viewer_cannot_upload(client, demo_accounts):
    headers = _headers(client, demo_accounts, role="viewer")

    response = _upload(client, headers, "app.log", "2026-11-30 10:00:00 INFO hello")

    assert response.status_code == 403


def test_search_filters_and_source_deletion(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    uploaded = _upload(
        client,
        headers,
        "mixed.log",
        "2026-11-30 10:00:00 ERROR service=api boom\n"
        "2026-11-30 10:00:01 INFO service=api fine\n",
    ).json()
    source_id = uploaded["source"]["id"]

    filtered = client.get("/api/v1/logs/events?level=ERROR", headers=headers).json()
    assert filtered["total"] == 1
    by_source = client.get(f"/api/v1/logs/events?log_source_id={source_id}", headers=headers).json()
    assert by_source["total"] == 2
    assert client.get("/api/v1/logs/services", headers=headers).json() == ["api"]

    admin_headers = _headers(client, demo_accounts, role="admin")
    removed = client.delete(f"/api/v1/logs/sources/{source_id}", headers=admin_headers)
    assert removed.status_code == 204
    assert client.get(f"/api/v1/logs/sources/{source_id}", headers=headers).status_code == 404
    remaining = client.get("/api/v1/logs/events", headers=headers).json()
    assert remaining["total"] == 0
