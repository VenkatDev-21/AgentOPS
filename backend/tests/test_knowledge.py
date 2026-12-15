"""Knowledge base ingestion and retrieval tests."""

from __future__ import annotations

from tests.conftest import auth_header, login

RUNBOOK = """# Payment gateway runbook

## Symptoms

Checkout requests return HTTP 502 and the payment gateway times out after five seconds.
The checkout service logs show `upstream connect error` for the payment-gateway pool.

## Diagnosis

1. Check the payment-gateway connection pool saturation metric.
2. Inspect recent deploys of the checkout service.
3. Compare p99 latency against the previous hour.

## Remediation

Drain the connection pool and restart the payment gateway client, then verify that
checkout success rate returns above 99 percent.

## Rollback

Restore the previous deployment and re-enable the feature flag.
"""


def _headers(client, demo_accounts, role: str = "engineer") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _upload(client, headers, filename: str = "runbook.md", content: str = RUNBOOK, **form):
    return client.post(
        "/api/v1/knowledge/documents",
        files={"file": (filename, content.encode(), "text/markdown")},
        data={key: value for key, value in form.items()},
        headers=headers,
    )


def test_markdown_upload_is_chunked_by_heading(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    response = _upload(client, headers, title="Payment gateway", tags="payments,runbook")
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["chunks_created"] >= 3
    document = body["document"]
    assert document["status"] == "ready"
    assert document["chunk_count"] == body["chunks_created"]
    assert document["tags"] == ["payments", "runbook"]

    chunks = client.get(
        f"/api/v1/knowledge/documents/{document['id']}/chunks", headers=headers
    ).json()
    titles = {item["section_title"] for item in chunks["items"]}
    assert {"Symptoms", "Diagnosis", "Remediation", "Rollback"} & titles


def test_search_ranks_the_relevant_section_first(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _upload(client, headers)

    response = client.post(
        "/api/v1/knowledge/search",
        json={"query": "gateway timeout upstream connect error", "top_k": 3},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    hits = response.json()["hits"]
    assert hits, "expected at least one retrieval hit"
    assert hits[0]["score"] > 0
    assert (
        "gateway" in hits[0]["content"].lower() or "timeout" in hits[0]["content"].lower()
    )


def test_duplicate_document_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    assert _upload(client, headers).status_code == 201
    duplicate = _upload(client, headers, title="Copy")
    assert duplicate.status_code == 409
    assert "already exists" in duplicate.json()["error"]["message"]


def test_unsupported_extension_is_rejected(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    response = _upload(client, headers, filename="runbook.exe", content="MZ binary")
    assert response.status_code == 422


def test_viewer_cannot_upload_but_can_search(client, demo_accounts):
    engineer = _headers(client, demo_accounts, "engineer")
    _upload(client, engineer)

    viewer = _headers(client, demo_accounts, "viewer")
    blocked = _upload(client, viewer)
    assert blocked.status_code == 403

    allowed = client.post(
        "/api/v1/knowledge/search",
        json={"query": "rollback"},
        headers=viewer,
    )
    assert allowed.status_code == 200


def test_only_admin_can_delete(client, demo_accounts):
    engineer = _headers(client, demo_accounts, "engineer")
    document_id = _upload(client, engineer).json()["document"]["id"]

    assert (
        client.delete(f"/api/v1/knowledge/documents/{document_id}", headers=engineer).status_code
        == 403
    )

    admin = _headers(client, demo_accounts, "admin")
    deleted = client.delete(f"/api/v1/knowledge/documents/{document_id}", headers=admin)
    assert deleted.status_code == 204

    stats = client.get("/api/v1/knowledge/stats", headers=admin).json()
    assert stats["documents"] == 0


def test_secrets_are_redacted_before_storage(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    content = (
        "# Credential rotation runbook\n\n"
        "Use api_key=AKIAIOSFODNN7EXAMPLE and password=Hunter2Hunter2 to rotate.\n"
    )
    response = _upload(client, headers, content=content)
    assert response.status_code == 201, response.text

    document_id = response.json()["document"]["id"]
    chunks = client.get(
        f"/api/v1/knowledge/documents/{document_id}/chunks", headers=headers
    ).json()
    text = " ".join(item["content"] for item in chunks["items"])
    assert "AKIAIOSFODNN7EXAMPLE" not in text
    assert "Hunter2Hunter2" not in text
