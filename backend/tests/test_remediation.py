"""Agentic remediation tests: AI root-cause fields, safety guards, fix flow.

These exercise real API and service paths with deterministic logic. No
repository code is executed, no sandbox exists in tests and no live model is
contacted; the live-provider test injects a fake provider object.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select

from app.core.security import create_access_token, hash_password
from app.core.timeutils import utcnow
from app.db.models.audit import AuditEvent, LLMUsageRecord
from app.db.models.code import (
    CodeAgentRun,
    Finding,
    FindingEvent,
    PatchProposal,
    Repository,
    RepositoryAuditEvent,
)
from app.db.models.enums import FindingStatus, RoleName
from app.db.models.identity import Organization, Role, User
from app.db.session import SessionLocal
from app.llm.base import LLMResponse
from app.services import code_finding_service
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login

SAFE_CONTENT = """import json
import os

def helper():
    return json.dumps({})
"""

TS_CONTENT = """export function same(a, b) {
  return a == b;
}
"""


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _create_repo(
    client, headers, full_name: str = "acme/payments-api", *, is_demo: bool = False
) -> dict:
    response = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": full_name,
            "description": "Repository used by remediation tests",
            "default_branch": "main",
            "language": "python",
            "is_private": True,
            "is_demo": is_demo,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _drain_worker() -> None:
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass


def _insert_finding(db, repository_id: str, **overrides) -> uuid.UUID:
    repository = db.get(Repository, uuid.UUID(repository_id))
    assert repository is not None
    now = utcnow()
    payload = {
        "organization_id": repository.organization_id,
        "repository_id": repository.id,
        "fingerprint": uuid.uuid4().hex + uuid.uuid4().hex,
        "rule_id": "F401",
        "title": "F401: `os` imported but unused",
        "description": "`os` imported but unused",
        "category": "lint",
        "severity": "medium",
        "confidence": 0.95,
        "scanner": "ruff",
        "file_path": "app/utils/helpers.py",
        "start_line": 2,
        "end_line": 2,
        "snippet": "import os",
        "evidence": {"column": 1, "fix_available": True},
        "remediation_hint": "Ruff offers an autofix.",
        "branch": "main",
        "first_seen_at": now,
        "last_seen_at": now,
        "occurrence_count": 1,
        "is_demo": False,
    }
    payload.update(overrides)
    finding = Finding(**payload)
    db.add(finding)
    db.commit()
    return finding.id


def _repo_events(db, repository_id: str) -> list[RepositoryAuditEvent]:
    db.expire_all()
    stmt = select(RepositoryAuditEvent).where(
        RepositoryAuditEvent.repository_id == uuid.UUID(repository_id)
    )
    return list(db.execute(stmt).scalars().all())


def _global_audit_actions(db) -> list[AuditEvent]:
    db.expire_all()
    return list(db.execute(select(AuditEvent)).scalars().all())


def _other_org_headers(db) -> dict[str, str]:
    organization = Organization(name="Other tenant", slug=f"other-{uuid.uuid4().hex[:8]}")
    db.add(organization)
    db.flush()
    user = User(
        organization_id=organization.id,
        email=f"admin@{organization.slug}.test",
        full_name="Other Admin",
        password_hash=hash_password("Other@12345"),
        is_active=True,
        roles=[db.query(Role).filter_by(name=RoleName.ADMIN).one()],
    )
    db.add(user)
    db.commit()
    token, _ = create_access_token(
        user_id=user.id,
        organization_id=organization.id,
        roles=[RoleName.ADMIN],
        token_version=user.token_version,
    )
    return auth_header(token)


class _FakeLiveProvider:
    name = "gemini"
    model = "gemini-test-model"

    def complete(self, messages, **kwargs) -> LLMResponse:
        payload = {
            "summary": "Model summary",
            "root_cause": "Model root cause",
            "reasoning": "Model reasoning",
            "confidence": 0.92,
            "affected_component": "server/config.js",
            "business_impact": "Model impact",
            "recommended_remediation": "Model remediation",
            "validation_steps": ["step one", "step two"],
            "auto_remediation_safe": True,
            "requires_manual_investigation": False,
        }
        return LLMResponse(
            text=json.dumps(payload),
            provider="gemini",
            model="gemini-test-model",
            prompt_tokens=100,
            completion_tokens=50,
            latency_ms=12,
            usage_reported=True,
        )


def test_investigation_records_structured_assessment_for_safe_finding(
    client, demo_accounts, db
):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(client, admin)
    finding_id = _insert_finding(db, repository["id"])

    response = client.post(
        f"/api/v1/code/findings/{finding_id}/investigate", json={}, headers=engineer
    )
    assert response.status_code == 200, response.text
    investigation = response.json()
    assert investigation["ai_generated"] is False
    assert investigation["provider"] == "deterministic"
    assert investigation["affected_component"] == "app/utils/helpers.py"
    assert "hypothesis" in investigation["business_impact"].lower()
    assert investigation["recommended_remediation"] == "Ruff offers an autofix."
    assert isinstance(investigation["validation_steps"], list)
    assert len(investigation["validation_steps"]) >= 4
    assert any("isolated branch" in step for step in investigation["validation_steps"])
    assert investigation["auto_remediation_safe"] is True
    assert investigation["requires_manual_investigation"] is False
    assert investigation["confidence"] > 0.5

    db.expire_all()
    agent_runs = (
        db.execute(
            select(CodeAgentRun).where(
                CodeAgentRun.investigation_id == uuid.UUID(investigation["id"])
            )
        )
        .scalars()
        .all()
    )
    assert {run.agent for run in agent_runs} >= {
        "evidence_collection",
        "root_cause_analysis",
        "fix_guidance",
        "remediation_plan",
    }
    audit = next(
        event
        for event in _global_audit_actions(db)
        if event.action == "code.finding_investigated"
    )
    assert audit.data["auto_remediation_safe"] is True
    assert audit.data["requires_manual_investigation"] is False


def test_investigation_flags_insufficient_evidence_and_high_risk_domains(
    client, demo_accounts, db
):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(client, admin)

    thin_id = _insert_finding(
        db,
        repository["id"],
        rule_id="B105",
        title="B105: hardcoded password",
        description="",
        category="security",
        severity="high",
        scanner="bandit",
        file_path="",
        start_line=None,
        end_line=None,
        snippet="",
        evidence={},
    )
    thin = client.post(
        f"/api/v1/code/findings/{thin_id}/investigate", json={}, headers=engineer
    )
    assert thin.status_code == 200, thin.text
    body = thin.json()
    assert body["requires_manual_investigation"] is True
    assert body["auto_remediation_safe"] is False
    assert body["confidence"] <= 0.25
    assert "manual investigation" in body["root_cause"].lower()
    assert body["affected_component"].startswith("Unspecified component")
    assert any("manually" in step.lower() for step in body["validation_steps"])

    risky_id = _insert_finding(
        db,
        repository["id"],
        rule_id="F401",
        title="F401: `os` imported but unused",
        description="`os` imported but unused",
        category="lint",
        severity="low",
        scanner="ruff",
        file_path="app/auth/session.py",
        start_line=2,
        snippet="import os",
        evidence={"column": 1},
    )
    risky = client.post(
        f"/api/v1/code/findings/{risky_id}/investigate", json={}, headers=engineer
    )
    assert risky.status_code == 200, risky.text
    rbody = risky.json()
    assert rbody["auto_remediation_safe"] is False
    assert rbody["requires_manual_investigation"] is False
    assert rbody["affected_component"] == "app/auth/session.py"
    assert any("manually" in step.lower() for step in rbody["validation_steps"])


def test_live_provider_investigation_enforces_safety_and_records_usage(
    client, demo_accounts, db, monkeypatch
):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(client, admin)
    finding_id = _insert_finding(
        db,
        repository["id"],
        rule_id="F401",
        title="F401: `os` imported but unused",
        description="`os` imported but unused",
        category="lint",
        severity="low",
        scanner="ruff",
        file_path="app/auth/session.py",
        start_line=2,
        snippet="import os",
        evidence={"column": 1},
    )

    monkeypatch.setattr(
        code_finding_service,
        "provider_status",
        lambda: {
            "provider": "gemini",
            "model": "gemini-test-model",
            "live": True,
            "configured": True,
        },
    )
    monkeypatch.setattr(code_finding_service, "get_provider", lambda: _FakeLiveProvider())

    response = client.post(
        f"/api/v1/code/findings/{finding_id}/investigate", json={}, headers=engineer
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ai_generated"] is True
    assert body["provider"] == "gemini"
    assert body["model"] == "gemini-test-model"
    assert body["root_cause"] == "Model root cause"
    assert body["confidence"] == 0.92
    # The model claimed auto-remediation was safe, but auth-path findings are
    # always overridden to unsafe by server-side invariants.
    assert body["auto_remediation_safe"] is False
    assert body["requires_manual_investigation"] is False

    db.expire_all()
    usage = list(db.execute(select(LLMUsageRecord)).scalars().all())
    assert len(usage) == 1
    assert usage[0].provider == "gemini"
    assert usage[0].model == "gemini-test-model"
    assert usage[0].prompt_tokens == 100
    assert usage[0].completion_tokens == 50
    assert usage[0].total_tokens == 150
    assert usage[0].operation == "code_finding_investigation"


def test_deterministic_fix_proposal_removes_unused_import_and_records_stages(
    client, demo_accounts, db
):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(client, admin)
    finding_id = _insert_finding(db, repository["id"])

    response = client.post(
        f"/api/v1/code/findings/{finding_id}/fix-proposals",
        json={"file_content": SAFE_CONTENT, "instructions": "remove the unused import"},
        headers=engineer,
    )
    assert response.status_code == 201, response.text
    patch = response.json()
    assert patch["status"] == "awaiting_approval"
    assert patch["validation_status"] == "partial"
    assert patch["validation_blocked"] is True
    assert patch["validation_summary"]["blocked"] is True
    assert patch["validation_summary"]["blocked_reason"] == "sandbox_not_configured"
    assert patch["generated_by"] == "agent"
    assert patch["provider"] == "deterministic"
    assert patch["risk_level"] == "low"
    assert patch["branch_name"].startswith("agentops/")
    assert "import os" in patch["diff"]
    assert "-import os" in patch["diff"]
    assert "+import os" not in patch["diff"]
    assert patch["files"][0]["path"] == "app/utils/helpers.py"
    assert patch["files"][0]["deletions"] == 1
    assert patch["files"][0]["additions"] == 0

    checks = {check["name"]: check["status"] for check in patch["validations"][0]["checks"]}
    assert checks["sandbox_validation"] == "blocked"
    assert checks["repository_tests"] == "not_run"

    events = _repo_events(db, repository["id"])
    actions = {event.action for event in events}
    assert {
        "agent.scan",
        "agent.analysis",
        "agent.planning",
        "agent.fix",
        "agent.validation",
        "agent.review",
        "patch.submitted",
    } <= actions
    by_action = {event.action: event for event in events}
    assert by_action["agent.validation"].data["status"] == "blocked"
    assert by_action["agent.validation"].data["validation_blocked"] is True
    assert by_action["agent.review"].data["status"] == "awaiting_human_review"

    audit = _global_audit_actions(db)
    stage_actions = [event for event in audit if event.action == "code.agent_stage"]
    assert len(stage_actions) == 6
    assert {event.data["stage"] for event in stage_actions} == {
        "scan",
        "analysis",
        "planning",
        "fix",
        "validation",
        "review",
    }
    assert any(event.action == "code.fix_proposal_generated" for event in audit)

    db.expire_all()
    finding_events = (
        db.execute(
            select(FindingEvent).where(FindingEvent.finding_id == finding_id)
        )
        .scalars()
        .all()
    )
    assert any(event.event_type == "patch_proposed" for event in finding_events)
    finding = db.get(Finding, finding_id)
    assert finding is not None
    assert str(finding.status) == "in_progress"

    # The author may not approve their own agent-assisted proposal.
    self_review = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=engineer,
    )
    assert self_review.status_code == 403, self_review.text
    no_ack = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved"},
        headers=admin,
    )
    assert no_ack.status_code == 422, no_ack.text
    approved = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["validation_blocked"] is True

    pull_request = client.post(
        f"/api/v1/code/patches/{patch['id']}/pull-request",
        json={"head_branch_ready": True},
        headers=admin,
    )
    assert pull_request.status_code == 201, pull_request.text
    record = pull_request.json()
    assert record["status"] == "blocked"
    assert record["blocked_reason"] in {"github_not_configured", "fix_branch_not_pushed"}
    assert record["url"] is None


def test_demo_scan_safe_fixture_completes_patch_approval_workflow(
    client, demo_accounts, db
):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(
        client, admin, full_name="acme/demo-helpers", is_demo=True
    )
    trigger = client.post(
        f"/api/v1/code/repositories/{repository['id']}/scans",
        json={"mode": "demo_fixture"},
        headers=admin,
    )
    assert trigger.status_code == 202, trigger.text
    _drain_worker()

    findings = client.get(
        "/api/v1/code/findings",
        params={"repository_id": repository["id"], "page_size": 50},
        headers=engineer,
    ).json()["items"]
    assert findings
    assert all(item["is_demo"] is True for item in findings)

    summary = next(
        item
        for item in findings
        if item["rule_id"] == "F401" and item["file_path"] == "app/utils/helpers.py"
    )
    detail = client.get(f"/api/v1/code/findings/{summary['id']}", headers=engineer).json()
    assert detail["is_demo"] is True
    assert detail["file_path"] == "app/utils/helpers.py"
    assert detail["start_line"] == 2
    assert detail["end_line"] == 2
    assert detail["evidence"] == {
        "column": 1,
        "url": "https://docs.astral.sh/ruff/rules/unused-import",
        "fix_available": True,
    }
    assert detail["remediation_hint"] == "Ruff offers an autofix."
    assert "synthetic" in detail["detection_source"].lower()

    # The original high-risk demo finding stays present and remains blocked.
    payment = next(
        item
        for item in findings
        if item["rule_id"] == "F401" and item["file_path"] == "app/payments/charge.py"
    )
    payment_blocked = client.post(
        f"/api/v1/code/findings/{payment['id']}/fix-proposals",
        json={"file_content": "from typing import Any\n"},
        headers=engineer,
    )
    assert payment_blocked.status_code == 422, payment_blocked.text
    assert payment_blocked.json()["error"]["details"]["reason"] == "high_risk_domain"

    investigation = client.post(
        f"/api/v1/code/findings/{summary['id']}/investigate", json={}, headers=engineer
    )
    assert investigation.status_code == 200, investigation.text
    assessment = investigation.json()
    assert assessment["provider"] == "deterministic"
    assert assessment["ai_generated"] is False
    assert assessment["affected_component"] == "app/utils/helpers.py"
    assert assessment["auto_remediation_safe"] is True
    assert assessment["requires_manual_investigation"] is False

    proposal = client.post(
        f"/api/v1/code/findings/{summary['id']}/fix-proposals",
        json={"file_content": SAFE_CONTENT, "instructions": "remove the unused import"},
        headers=engineer,
    )
    assert proposal.status_code == 201, proposal.text
    patch = proposal.json()
    assert patch["status"] == "awaiting_approval"
    assert patch["validation_status"] == "partial"
    assert patch["validation_blocked"] is True
    assert patch["validation_summary"]["mode"] == "static_only"
    assert patch["validation_summary"]["blocked_reason"] == "sandbox_not_configured"
    assert patch["provider"] == "deterministic"
    assert patch["generated_by"] == "agent"
    assert patch["files"][0]["path"] == "app/utils/helpers.py"
    assert patch["files"][0]["additions"] == 0
    assert patch["files"][0]["deletions"] == 1
    assert "-import os" in patch["diff"]
    assert "+import os" not in patch["diff"]

    validation = patch["validations"][-1]
    assert validation["mode"] == "static_only"
    assert validation["tests_status"] == "not_run"
    checks = {check["name"]: check["status"] for check in validation["checks"]}
    assert checks == {
        "diff_parses": "pass",
        "ci_configuration_untouched": "pass",
        "no_secret_literals": "pass",
        "diff_size": "pass",
        "repository_tests": "not_run",
        "sandbox_validation": "blocked",
    }

    self_review = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=engineer,
    )
    assert self_review.status_code == 403, self_review.text
    no_ack = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved"},
        headers=admin,
    )
    assert no_ack.status_code == 422, no_ack.text
    approved = client.post(
        f"/api/v1/code/patches/{patch['id']}/decision",
        json={"decision": "approved", "acknowledge_tests_not_run": True},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text
    approved_patch = approved.json()
    assert approved_patch["status"] == "approved"
    assert approved_patch["validation_blocked"] is True
    assert approved_patch["approvals"][-1]["acknowledged_tests_not_run"] is True
    assert approved_patch["approvals"][-1]["decided_by"]["full_name"] == "Aarav Mehta"

    pull_request = client.post(
        f"/api/v1/code/patches/{patch['id']}/pull-request",
        json={"head_branch_ready": True},
        headers=admin,
    )
    assert pull_request.status_code == 201, pull_request.text
    record = pull_request.json()
    assert record["status"] == "blocked"
    assert record["blocked_reason"] == "github_not_configured"
    assert record["url"] is None
    assert record["number"] is None

    repo_actions = {event.action for event in _repo_events(db, repository["id"])}
    assert {
        "scan.queued",
        "scan.started",
        "scan.succeeded",
        "investigation.started",
        "investigation.completed",
        "agent.scan",
        "agent.analysis",
        "agent.planning",
        "agent.fix",
        "agent.validation",
        "agent.review",
        "patch.submitted",
        "patch.approved",
        "pull_request.requested",
        "pull_request.blocked",
    } <= repo_actions

    global_events = _global_audit_actions(db)
    global_actions = {event.action for event in global_events}
    assert {
        "code.scan_requested",
        "code.finding_investigated",
        "code.fix_proposal_blocked",
        "code.fix_proposal_generated",
        "code.patch_approved",
        "code.pull_request_blocked",
    } <= global_actions
    safe_stage_actions = [
        event
        for event in global_events
        if event.action == "code.agent_stage" and str(event.entity_id) == summary["id"]
    ]
    assert len(safe_stage_actions) == 6

    db.expire_all()
    finding_row = db.get(Finding, uuid.UUID(summary["id"]))
    assert finding_row is not None
    assert str(finding_row.status) == "in_progress"
    patch_row = db.get(PatchProposal, uuid.UUID(patch["id"]))
    assert patch_row is not None
    assert str(patch_row.status) == "approved"


def test_fix_proposal_tightens_loose_equality(client, demo_accounts, db):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(client, admin, full_name="acme/web-console")
    finding_id = _insert_finding(
        db,
        repository["id"],
        rule_id="eqeqeq",
        title="eqeqeq: Expected '===' and instead saw '=='.",
        description="Expected '===' and instead saw '=='.",
        category="lint",
        severity="low",
        scanner="eslint",
        file_path="web/src/utils/format.ts",
        start_line=2,
        snippet="return a == b;",
        evidence={"column": 12},
        remediation_hint="",
    )

    response = client.post(
        f"/api/v1/code/findings/{finding_id}/fix-proposals",
        json={"file_content": TS_CONTENT},
        headers=engineer,
    )
    assert response.status_code == 201, response.text
    patch = response.json()
    assert patch["status"] == "awaiting_approval"
    assert patch["files"][0]["path"] == "web/src/utils/format.ts"
    assert patch["files"][0]["additions"] == 1
    assert patch["files"][0]["deletions"] == 1
    assert "-  return a == b;" in patch["diff"]
    assert "+  return a === b;" in patch["diff"]


def test_fix_proposal_blocks_high_risk_unsupported_and_incomplete_requests(
    client, demo_accounts, db
):
    admin = _headers(client, demo_accounts, "admin")
    engineer = _headers(client, demo_accounts, "engineer")
    repository = _create_repo(client, admin)
    url = "/api/v1/code/findings/{}/fix-proposals"

    payment_path_id = _insert_finding(
        db, repository["id"], file_path="app/payments/charge.py", start_line=1
    )
    payment_path = client.post(
        url.format(payment_path_id),
        json={"file_content": "import os\n"},
        headers=engineer,
    )
    assert payment_path.status_code == 422, payment_path.text
    assert payment_path.json()["error"]["details"]["reason"] == "high_risk_domain"

    database_id = _insert_finding(
        db,
        repository["id"],
        rule_id="F401",
        title="F401: `os` imported but unused",
        description="`os` imported but unused",
        category="database",
        severity="medium",
        scanner="ruff",
        file_path="app/db/orders.py",
        start_line=1,
        snippet="import os",
        evidence={"column": 1},
    )
    database_rule = client.post(
        url.format(database_id),
        json={"file_content": "import os\n"},
        headers=engineer,
    )
    assert database_rule.status_code == 422, database_rule.text
    assert database_rule.json()["error"]["details"]["reason"] == "high_risk_domain"

    unsupported_id = _insert_finding(
        db,
        repository["id"],
        rule_id="B008",
        title="B008: Do not perform function call in argument defaults",
        description="Do not perform function call in argument defaults",
        file_path="app/utils/api.py",
        start_line=1,
    )
    unsupported = client.post(
        url.format(unsupported_id),
        json={"file_content": "def handler(now=datetime.utcnow()):\n    return now\n"},
        headers=engineer,
    )
    assert unsupported.status_code == 422, unsupported.text
    assert unsupported.json()["error"]["details"]["reason"] == "not_auto_remediable"

    safe_id = _insert_finding(db, repository["id"])
    no_content = client.post(url.format(safe_id), json={}, headers=engineer)
    assert no_content.status_code == 422, no_content.text
    assert no_content.json()["error"]["details"]["reason"] == "file_content_required"

    wrong_content = client.post(
        url.format(safe_id),
        json={"file_content": "value = 1\n"},
        headers=engineer,
    )
    assert wrong_content.status_code == 422, wrong_content.text
    assert wrong_content.json()["error"]["details"]["reason"] == "fix_generation_failed"

    thin_id = _insert_finding(
        db,
        repository["id"],
        rule_id="B105",
        title="B105: hardcoded password",
        description="",
        category="security",
        severity="high",
        scanner="bandit",
        file_path="",
        start_line=None,
        end_line=None,
        snippet="",
        evidence={},
    )
    thin = client.post(
        url.format(thin_id), json={"file_content": "x = 1\n"}, headers=engineer
    )
    assert thin.status_code == 422, thin.text
    assert thin.json()["error"]["details"]["reason"] == "manual_investigation_required"

    closed_id = _insert_finding(
        db, repository["id"], status=FindingStatus.FIXED
    )
    closed = client.post(
        url.format(closed_id), json={"file_content": SAFE_CONTENT}, headers=engineer
    )
    assert closed.status_code == 409, closed.text

    db.expire_all()
    assert db.execute(select(PatchProposal)).scalars().all() == []
    events = _repo_events(db, repository["id"])
    blocked = [event for event in events if event.action == "agent.planning"]
    assert any(event.data.get("status") == "blocked" for event in blocked)
    audit = _global_audit_actions(db)
    assert any(event.action == "code.fix_proposal_blocked" for event in audit)


def test_fix_proposal_requires_authentication_and_is_org_scoped(client, demo_accounts, db):
    admin = _headers(client, demo_accounts, "admin")
    repository = _create_repo(client, admin)
    finding_id = _insert_finding(db, repository["id"])
    url = f"/api/v1/code/findings/{finding_id}/fix-proposals"

    anonymous = client.post(url, json={"file_content": SAFE_CONTENT})
    assert anonymous.status_code == 401, anonymous.text

    stranger = _other_org_headers(db)
    missing = client.post(url, json={"file_content": SAFE_CONTENT}, headers=stranger)
    assert missing.status_code == 404, missing.text
