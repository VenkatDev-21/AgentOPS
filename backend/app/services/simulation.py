"""Simulated action execution.

Hard rules enforced here, not in prompts:

* Only action types in ``ACTION_CATALOG`` can run. An LLM cannot invent one.
* A sensitive action needs a matching, unexpired, unconsumed approval.
* Execution is idempotent per (action, approval); a retry returns the first
  result instead of running twice.
* Nothing leaves the process: no shell, no SSH, no HTTP call to production.
  ``is_simulated`` is always true in this build.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, UnprocessableError
from app.core.timeutils import utcnow
from app.db.models.enums import (
    ActionStatus,
    ApprovalStatus,
    ExecutionStatus,
    PlanStatus,
    RiskLevel,
)
from app.db.models.identity import User
from app.db.models.incident import Incident
from app.db.models.remediation import ActionExecution, Approval, RemediationAction, RemediationPlan
from app.repositories.incidents import IncidentRepository
from app.services.audit_service import record_audit


@dataclass(frozen=True)
class ActionSpec:
    label: str
    description: str
    risk: str
    requires_approval: bool
    parameters: tuple[str, ...]


ACTION_CATALOG: dict[str, ActionSpec] = {
    "restart_service": ActionSpec(
        label="Restart service",
        description="Rolling restart of the target service instances.",
        risk=RiskLevel.MEDIUM,
        requires_approval=True,
        parameters=("service", "reason"),
    ),
    "drain_connection_pool": ActionSpec(
        label="Drain connection pool",
        description="Recycle pooled connections to clear poisoned or leaked connections.",
        risk=RiskLevel.LOW,
        requires_approval=True,
        parameters=("service", "pool"),
    ),
    "rollback_deployment": ActionSpec(
        label="Roll back deployment",
        description="Redeploy the previous known-good release.",
        risk=RiskLevel.HIGH,
        requires_approval=True,
        parameters=("service", "target_version"),
    ),
    "scale_replicas": ActionSpec(
        label="Scale replicas",
        description="Increase replica count within the configured maximum.",
        risk=RiskLevel.MEDIUM,
        requires_approval=True,
        parameters=("service", "replicas"),
    ),
    "clear_cache": ActionSpec(
        label="Clear cache",
        description="Invalidate the service cache and warm it from the primary store.",
        risk=RiskLevel.LOW,
        requires_approval=False,
        parameters=("service", "cache"),
    ),
    "toggle_feature_flag": ActionSpec(
        label="Toggle feature flag",
        description="Disable a feature flag to shed load or bypass faulty code.",
        risk=RiskLevel.MEDIUM,
        requires_approval=True,
        parameters=("flag", "state"),
    ),
    "raise_rate_limit": ActionSpec(
        label="Raise rate limit",
        description="Temporarily raise an upstream rate limit after confirming capacity.",
        risk=RiskLevel.LOW,
        requires_approval=True,
        parameters=("service", "limit"),
    ),
}

ALLOWED_ACTION_TYPES = frozenset(ACTION_CATALOG)


def action_catalog_payload() -> list[dict]:
    return [
        {
            "action_type": name,
            "label": spec.label,
            "description": spec.description,
            "risk_level": str(spec.risk),
            "requires_approval": spec.requires_approval,
            "parameters": list(spec.parameters),
        }
        for name, spec in ACTION_CATALOG.items()
    ]


def sanitize_action(action: dict) -> dict | None:
    """Validate an agent-proposed action against the allow-list."""
    if not isinstance(action, dict):
        return None
    action_type = str(action.get("action_type") or "")
    spec = ACTION_CATALOG.get(action_type)
    if spec is None:
        return None
    raw_parameters = action.get("parameters")
    parameters = raw_parameters if isinstance(raw_parameters, dict) else {}
    cleaned = {
        str(key)[:40]: str(value)[:200]
        for key, value in list(parameters.items())[:12]
        if isinstance(key, str)
    }
    risk = str(action.get("risk_level") or spec.risk)
    if risk not in {str(level) for level in RiskLevel}:
        risk = str(spec.risk)
    return {
        "action_type": action_type,
        "title": str(action.get("title") or spec.label)[:255],
        "description": str(action.get("description") or spec.description)[:2000],
        "parameters": cleaned,
        "risk_level": risk,
        "requires_approval": bool(action.get("requires_approval", spec.requires_approval)),
        "expected_result": str(action.get("expected_result") or "")[:1000],
        "rollback_guidance": str(action.get("rollback_guidance") or "")[:1000] or None,
    }


def _idempotency_key(action: RemediationAction, approval: Approval | None) -> str:
    raw = f"{action.id}|{approval.id if approval else 'manual'}"
    return hashlib.sha256(raw.encode()).hexdigest()[:120]


def _simulate(
    action: RemediationAction,
    service_error_rate: float | None,
    response_time: float | None,
) -> dict:
    digest = hashlib.sha256(f"{action.id}:{action.action_type}".encode()).digest()
    succeeded = digest[0] % 13 != 0  # ~92% success, deterministic per action
    duration_ms = 800 + int.from_bytes(digest[1:3], "big") % 4_200
    before = {
        "response_time_ms": response_time if response_time is not None else 240.0,
        "error_rate": service_error_rate if service_error_rate is not None else 0.12,
    }
    if succeeded:
        after = {
            "response_time_ms": round(before["response_time_ms"] * 0.55, 1),
            "error_rate": round(before["error_rate"] * 0.2, 4),
        }
    else:
        after = {
            "response_time_ms": round(before["response_time_ms"] * 1.05, 1),
            "error_rate": round(before["error_rate"] * 0.95, 4),
        }
    return {
        "succeeded": succeeded,
        "duration_ms": duration_ms,
        "metrics_before": before,
        "metrics_after": after,
        "output": (
            f"Simulated '{action.action_type}' on service {action.parameters.get('service', 'target')}: "
            f"{'completed' if succeeded else 'did not converge'}. "
            "No production system was contacted."
        ),
    }


def execute_action(
    db: Session,
    action: RemediationAction,
    *,
    actor: User | None,
    approval: Approval | None = None,
    plan: RemediationPlan | None = None,
) -> ActionExecution:
    if action.action_type not in ACTION_CATALOG:
        raise UnprocessableError(f"Action type '{action.action_type}' is not allow-listed.")

    plan = plan or db.get(RemediationPlan, action.plan_id)
    if plan is None:
        raise UnprocessableError("The action does not belong to a plan.")

    if action.requires_approval:
        if approval is None:
            approval = db.execute(
                select(Approval).where(
                    Approval.action_id == action.id, Approval.status == ApprovalStatus.APPROVED
                )
            ).scalars().first()
        if approval is None or approval.status != ApprovalStatus.APPROVED or approval.consumed_at:
            raise ConflictError("This action requires an approved, unconsumed approval.")
        if approval.expires_at is not None:
            expires = approval.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            if expires < datetime.now(UTC):
                approval.status = ApprovalStatus.EXPIRED
                db.flush()
                raise ConflictError("The approval has expired; request a new decision.")

    key = _idempotency_key(action, approval)
    existing = db.execute(
        select(ActionExecution).where(ActionExecution.idempotency_key == key)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    service = None
    if action.target_service_id is not None:
        from app.db.models.service import Service

        service = db.get(Service, action.target_service_id)

    simulation = _simulate(
        action,
        service.error_rate if service is not None else None,
        service.response_time_ms if service is not None else None,
    )

    action.status = ActionStatus.EXECUTING
    plan.status = PlanStatus.EXECUTING
    db.flush()

    finished_at = utcnow()
    started_at = finished_at - timedelta(milliseconds=simulation["duration_ms"])
    execution = ActionExecution(
        action_id=action.id,
        plan_id=plan.id,
        incident_id=plan.incident_id,
        approval_id=approval.id if approval else None,
        executed_by_id=actor.id if actor else None,
        idempotency_key=key,
        status=ExecutionStatus.SUCCEEDED if simulation["succeeded"] else ExecutionStatus.FAILED,
        started_at=started_at,
        completed_at=finished_at,
        duration_ms=simulation["duration_ms"],
        output=simulation["output"],
        result={"simulated": True, "action_type": action.action_type},
        error_message=None if simulation["succeeded"] else "Simulated execution did not converge.",
        is_simulated=True,
        metrics_before=simulation["metrics_before"],
        metrics_after=simulation["metrics_after"],
    )
    db.add(execution)

    action.status = ActionStatus.SUCCEEDED if simulation["succeeded"] else ActionStatus.FAILED
    if approval is not None:
        approval.consumed_at = utcnow()

    _refresh_plan_status(db, plan)

    incident = db.get(Incident, plan.incident_id)
    if incident is not None:
        IncidentRepository(db).add_timeline_event(
            incident,
            event_type="action_executed",
            message=(
                f"Simulated action '{action.title}' "
                f"{'succeeded' if simulation['succeeded'] else 'failed'}."
            ),
            actor_type="agent",
            actor_id=actor.id if actor else None,
            data={
                "action_id": str(action.id),
                "execution_id": str(execution.id),
                "is_simulated": True,
            },
        )

    record_audit(
        db,
        action="action.executed",
        entity_type="remediation_action",
        entity_id=action.id,
        description=f"Simulated execution of '{action.title}'",
        actor=actor,
        organization_id=plan.organization_id,
        data={
            "execution_id": str(execution.id),
            "succeeded": simulation["succeeded"],
            "simulated": True,
        },
    )
    db.flush()
    return execution


def _refresh_plan_status(db: Session, plan: RemediationPlan) -> None:
    db.flush()
    actions = list(plan.actions)
    if not actions:
        return
    statuses = {str(action.status) for action in actions}
    if statuses & {str(ActionStatus.PENDING), str(ActionStatus.AWAITING_APPROVAL)}:
        return
    if str(ActionStatus.EXECUTING) in statuses:
        plan.status = PlanStatus.EXECUTING
        return
    succeeded = str(ActionStatus.SUCCEEDED) in statuses
    if succeeded:
        plan.status = PlanStatus.COMPLETED
    elif statuses & {str(ActionStatus.FAILED)}:
        plan.status = PlanStatus.FAILED


__all__ = [
    "ACTION_CATALOG",
    "ALLOWED_ACTION_TYPES",
    "action_catalog_payload",
    "execute_action",
    "sanitize_action",
]
