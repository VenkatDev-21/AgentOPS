"""Audit Center: append-only trail, live filters and model usage accounting."""

from __future__ import annotations

from datetime import date

from app.db.models.audit import LLMUsageRecord
from app.db.models.identity import User
from app.llm.client import estimate_cost
from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _register_repository(client, headers, full_name: str = "acme/ledger-api") -> dict:
    response = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": full_name,
            "description": "Repository used by audit trail tests",
            "default_branch": "main",
            "language": "python",
            "is_private": True,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_audit_trail_is_admin_only(client, demo_accounts):
    engineer = _headers(client, demo_accounts, "engineer")

    for path in (
        "/api/v1/audit",
        "/api/v1/audit/summary",
        "/api/v1/audit/usage",
        "/api/v1/audit/usage/summary",
    ):
        assert client.get(path).status_code == 401, path
        response = client.get(path, headers=engineer)
        assert response.status_code == 403, f"engineer {path}: {response.text}"


def test_admin_reads_the_trail_with_filters(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    repository = _register_repository(client, headers)

    listing = client.get("/api/v1/audit", headers=headers)
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["total"] >= 1
    actions = {item["action"] for item in body["items"]}
    assert "code.repository_registered" in actions
    created = next(
        item for item in body["items"] if item["action"] == "code.repository_registered"
    )
    assert created["entity_type"] == "repository"
    assert created["entity_id"] == repository["id"]
    assert created["actor_label"]

    filtered = client.get("/api/v1/audit?action=code.repository_registered", headers=headers)
    assert filtered.status_code == 200, filtered.text
    assert {item["action"] for item in filtered.json()["items"]} == {
        "code.repository_registered"
    }

    by_entity = client.get("/api/v1/audit?entity_type=repository", headers=headers)
    assert by_entity.status_code == 200, by_entity.text
    assert by_entity.json()["total"] >= 1

    searched = client.get("/api/v1/audit?q=ledger", headers=headers)
    assert searched.status_code == 200, searched.text
    assert searched.json()["total"] >= 1
    assert {item["action"] for item in searched.json()["items"]} == {
        "code.repository_registered"
    }

    missing = client.get("/api/v1/audit?q=no-such-action", headers=headers)
    assert missing.status_code == 200, missing.text
    assert missing.json()["total"] == 0


def test_audit_summary_reports_volume_and_actions(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _register_repository(client, headers)

    response = client.get("/api/v1/audit/summary", headers=headers)

    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["total_events"] >= 1
    assert summary["top_actions"], "top actions must be aggregated"
    counted = {entry["action"]: entry["count"] for entry in summary["top_actions"]}
    assert counted.get("code.repository_registered", 0) >= 1
    assert "code.repository_registered" in summary["available_actions"]
    assert sum(counted.values()) <= summary["total_events"]


def test_usage_endpoints_filter_and_aggregate_records(client, db, demo_accounts):
    headers = _headers(client, demo_accounts)
    admin = db.query(User).filter_by(email=demo_accounts["admin"]["email"]).one()
    db.add_all(
        [
            LLMUsageRecord(
                organization_id=admin.organization_id,
                agent_name="code_investigation",
                provider="gemini",
                model="unlisted-model",
                operation="code_finding_investigation",
                prompt_tokens=120,
                completion_tokens=40,
                total_tokens=160,
                latency_ms=95,
                estimated_cost_usd=0.0,
                usage_status="unpriced",
                success=True,
            ),
            LLMUsageRecord(
                organization_id=admin.organization_id,
                agent_name="intake",
                provider="mock",
                model="gemini-3.8-flash",
                operation="mock",
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                latency_ms=5,
                estimated_cost_usd=0.0,
                usage_status="zero_usage",
                success=True,
            ),
        ]
    )
    db.commit()

    usage = client.get("/api/v1/audit/usage", headers=headers)
    assert usage.status_code == 200, usage.text
    records = usage.json()
    assert records["total"] == 2
    for record in records["items"]:
        assert record["total_tokens"] == record["prompt_tokens"] + record["completion_tokens"]

    filtered = client.get(
        "/api/v1/audit/usage?agent_name=code_investigation&provider=gemini",
        headers=headers,
    )
    assert filtered.status_code == 200, filtered.text
    filtered_items = filtered.json()["items"]
    assert {item["agent_name"] for item in filtered_items} == {"code_investigation"}
    assert {item["provider"] for item in filtered_items} == {"gemini"}

    summary = client.get("/api/v1/audit/usage/summary", headers=headers)
    assert summary.status_code == 200, summary.text
    totals = summary.json()
    assert totals["calls"] == 2
    assert totals["total_tokens"] == 160
    assert totals["failures"] == 0
    assert totals["by_agent"], "per-agent breakdown must be present"
    assert {row["agent_name"] for row in totals["by_agent"]} >= {
        "code_investigation",
        "intake",
    }
    assert totals["average_latency_ms"] >= 0


def test_usage_ledger_distinguishes_four_accounting_states(
    client, db, demo_accounts
):
    headers = _headers(client, demo_accounts)
    admin = db.query(User).filter_by(email=demo_accounts["admin"]["email"]).one()
    known_cost = estimate_cost("gemini-3.8-flash", 1_000_000, 0, at=date(2026, 12, 15))
    assert known_cost == 0.75
    rows = [
        LLMUsageRecord(
            organization_id=admin.organization_id,
            agent_name="intake",
            provider="gemini",
            model="gemini-3.8-flash",
            operation="priced",
            prompt_tokens=1_000_000,
            completion_tokens=0,
            total_tokens=1_000_000,
            latency_ms=120,
            estimated_cost_usd=known_cost,
            usage_status="priced",
            success=True,
        ),
        # Legacy row without a persisted status: zero tokens cannot prove a
        # provider-confirmed zero, so it must resolve to usage_unknown.
        LLMUsageRecord(
            organization_id=admin.organization_id,
            agent_name="intake",
            provider="gemini",
            model="gemini-3.8-flash",
            operation="timeout",
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            latency_ms=500,
            estimated_cost_usd=0.0,
            success=False,
            error_message="timed out",
        ),
        LLMUsageRecord(
            organization_id=admin.organization_id,
            agent_name="verification",
            provider="gemini",
            model="gemini-3.8-flash",
            operation="zero",
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            latency_ms=40,
            estimated_cost_usd=0.0,
            usage_status="zero_usage",
            success=True,
        ),
        LLMUsageRecord(
            organization_id=admin.organization_id,
            agent_name="root_cause",
            provider="openai",
            model="unlisted-model",
            operation="unpriced",
            prompt_tokens=500,
            completion_tokens=50,
            total_tokens=550,
            latency_ms=80,
            estimated_cost_usd=0.0,
            usage_status="unpriced",
            success=True,
        ),
    ]
    db.add_all(rows)
    db.commit()

    ledger = client.get("/api/v1/audit/usage?page_size=50", headers=headers)
    assert ledger.status_code == 200, ledger.text
    items = ledger.json()["items"]
    by_key = {(item["agent_name"], item["operation"]): item for item in items}
    priced = by_key[("intake", "priced")]
    assert priced["pricing_status"] == "priced"
    assert priced["estimated_cost_usd"] == known_cost
    unknown = by_key[("intake", "timeout")]
    assert unknown["pricing_status"] == "usage_unknown"
    assert unknown["estimated_cost_usd"] == 0.0
    zero = by_key[("verification", "zero")]
    assert zero["pricing_status"] == "zero_usage"
    assert zero["estimated_cost_usd"] == 0.0
    unpriced = by_key[("root_cause", "unpriced")]
    assert unpriced["pricing_status"] == "unpriced"
    assert unpriced["estimated_cost_usd"] == 0.0
    # A zero numeric estimate never proves free usage on its own: the status
    # distinguishes unknown/unpriced rows from provider-confirmed zero usage.
    assert zero["estimated_cost_usd"] == unknown["estimated_cost_usd"] == 0.0
    assert zero["pricing_status"] != unknown["pricing_status"]
    # Existing response fields remain available for older clients.
    for field in (
        "id",
        "agent_run_id",
        "agent_name",
        "provider",
        "model",
        "operation",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "latency_ms",
        "estimated_cost_usd",
        "success",
        "error_message",
        "created_at",
    ):
        assert field in unpriced

    summary = client.get("/api/v1/audit/usage/summary", headers=headers)
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["calls"] == 4
    assert body["total_tokens"] == 1_000_550
    assert body["estimated_cost_usd"] == known_cost
    assert body["priced_calls"] == 1
    assert body["unpriced_calls"] == 1
    assert body["zero_usage_calls"] == 1
    assert body["usage_unknown_calls"] == 1
    assert body["cost_complete"] is False
    assert body["failures"] == 1
    by_agent = {row["agent_name"]: row for row in body["by_agent"]}
    assert by_agent["intake"]["calls"] == 2
    assert by_agent["intake"]["priced_calls"] == 1
    assert by_agent["intake"]["usage_unknown_calls"] == 1
    assert by_agent["intake"]["unpriced_calls"] == 0
    assert by_agent["intake"]["cost_complete"] is False
    assert by_agent["verification"]["calls"] == 1
    assert by_agent["verification"]["zero_usage_calls"] == 1
    assert by_agent["verification"]["cost_complete"] is True
    assert by_agent["root_cause"]["calls"] == 1
    assert by_agent["root_cause"]["unpriced_calls"] == 1
    assert by_agent["root_cause"]["cost_complete"] is False
