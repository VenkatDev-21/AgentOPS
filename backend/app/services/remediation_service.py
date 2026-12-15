"""Remediation plans, manual execution of approved actions and cancellation.

Safety rules live in :mod:`app.services.simulation`; this module is the API-facing
orchestration around it:

* an action can only run when its approval is approved, unexpired and unconsumed;
* a cancelled plan cannot execute anything afterwards;
* every state change is written to the incident timeline and the audit trail.
"""

from __future__ import annotations

import uuid

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.core.timeutils import utcnow
from app.db.models.enums import (
    ActionStatus,
    ApprovalStatus,
    PlanStatus,
)
from app.db.models.identity import User
from app.db.models.incident import Incident
from app.db.models.remediation import RemediationPlan
from app.repositories.incidents import IncidentRepository
from app.repositories.remediation import (
    ApprovalRepository,
    ExecutionRepository,
    RemediationPlanRepository,
)
from app.schemas.common import Page
from app.schemas.remediation import (
    ActionCatalogItem,
    ActionCatalogResponse,
    ExecutionResponse,
    RemediationPlanResponse,
    RemediationPlanSummary,
)
from app.services.audit_service import record_audit
from app.services.simulation import action_catalog_payload, execute_action

_OPERATOR_ROLES = {"admin", "engineer"}
_TERMINAL_PLAN_STATUSES = {PlanStatus.COMPLETED, PlanStatus.CANCELLED, PlanStatus.FAILED}


def sync_plan_status(db: Session, plan: RemediationPlan) -> None:
    """Re-derive the plan status from its approvals and actions.

    Called after every approval decision. The plan is a projection of its
    children, so deriving instead of incrementally mutating avoids drift.
    """
    db.flush()
    if str(plan.status) in {str(status) for status in _TERMINAL_PLAN_STATUSES}:
        return
    if str(plan.status) == str(PlanStatus.EXECUTING):
        return

    approvals = list(plan.approvals)
    pending = [item for item in approvals if item.status == ApprovalStatus.PENDING]
    approved = [item for item in approvals if item.status == ApprovalStatus.APPROVED]

    if pending:
        plan.status = (
            PlanStatus.PARTIALLY_APPROVED if approved else PlanStatus.PENDING_APPROVAL
        )
        return
    if approved:
        plan.status = PlanStatus.APPROVED
        return
    if approvals and all(
        item.status
        in {
            ApprovalStatus.REJECTED,
            ApprovalStatus.CHANGES_REQUESTED,
            ApprovalStatus.EXPIRED,
        }
        for item in approvals
    ):
        plan.status = PlanStatus.REJECTED


class RemediationService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.plans = RemediationPlanRepository(db)
        self.approvals = ApprovalRepository(db)
        self.executions = ExecutionRepository(db)
        self.incidents = IncidentRepository(db)

    # ------------------------------------------------------------------- reads
    def catalog(self) -> ActionCatalogResponse:
        return ActionCatalogResponse(
            simulated=True,
            actions=[ActionCatalogItem(**item) for item in action_catalog_payload()],
        )

    def list_plans(
        self,
        actor: User,
        *,
        incident_id: uuid.UUID | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> Page[RemediationPlanSummary]:
        result = self.plans.search(
            organization_id=actor.organization_id,
            incident_id=incident_id,
            status=status,
            page=page,
            page_size=page_size,
        )
        items = [RemediationPlanSummary.of(plan) for plan in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_plan(self, actor: User, plan_id: uuid.UUID) -> RemediationPlanResponse:
        return RemediationPlanResponse.of(self._plan_or_404(actor, plan_id))

    def list_executions(
        self,
        actor: User,
        *,
        incident_id: uuid.UUID | None = None,
        plan_id: uuid.UUID | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Page[ExecutionResponse]:
        result = self.executions.search(
            organization_id=actor.organization_id,
            incident_id=incident_id,
            plan_id=plan_id,
            page=page,
            page_size=page_size,
        )
        items = [ExecutionResponse.of(execution) for execution in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    # ------------------------------------------------------------------ writes
    def execute(
        self,
        actor: User,
        plan_id: uuid.UUID,
        action_id: uuid.UUID,
        request: Request | None = None,
    ) -> ExecutionResponse:
        """Run one approved action in the simulated environment."""
        self._assert_operator(actor)
        plan = self._plan_or_404(actor, plan_id)

        if str(plan.status) == str(PlanStatus.CANCELLED):
            raise ConflictError("This plan was cancelled and cannot be executed.")

        action = next((item for item in plan.actions if item.id == action_id), None)
        if action is None:
            raise NotFoundError("Remediation action not found.")

        if action.status in {ActionStatus.SUCCEEDED, ActionStatus.EXECUTING}:
            raise ConflictError(
                f"Action '{action.title}' is already {action.status}.",
                details={"status": str(action.status)},
            )
        if action.status == ActionStatus.REJECTED:
            raise ConflictError("This action was rejected and cannot be executed.")

        if action.requires_approval:
            approved = next(
                (
                    item
                    for item in plan.approvals
                    if item.action_id == action.id
                    and item.status == ApprovalStatus.APPROVED
                    and item.consumed_at is None
                ),
                None,
            )
            if approved is None:
                raise ConflictError(
                    "A human must approve this action before it can be executed."
                )
        else:
            approved = None

        execution = execute_action(self.db, action, actor=actor, approval=approved, plan=plan)
        record_audit(
            self.db,
            action="remediation.action_executed",
            entity_type="remediation_plan",
            entity_id=plan.id,
            description=f"Simulated execution of '{action.title}'",
            actor=actor,
            request=request,
            data={
                "action_id": str(action.id),
                "execution_id": str(execution.id),
                "simulated": True,
            },
        )
        self.db.commit()
        return ExecutionResponse.of(execution)

    def cancel_plan(
        self, actor: User, plan_id: uuid.UUID, request: Request | None = None
    ) -> RemediationPlanResponse:
        self._assert_operator(actor)
        plan = self._plan_or_404(actor, plan_id)
        if str(plan.status) == str(PlanStatus.COMPLETED):
            raise ConflictError("A completed plan cannot be cancelled.")

        now = utcnow()
        plan.status = PlanStatus.CANCELLED
        for action in plan.actions:
            if action.status in {
                ActionStatus.PENDING,
                ActionStatus.AWAITING_APPROVAL,
                ActionStatus.APPROVED,
            }:
                action.status = ActionStatus.SKIPPED
        for approval in plan.approvals:
            if approval.status == ApprovalStatus.PENDING:
                approval.status = ApprovalStatus.REJECTED
                approval.decided_by_id = actor.id
                approval.decided_at = now
                approval.decision_comment = "Plan cancelled by operator."

        incident = self.db.get(Incident, plan.incident_id)
        if incident is not None:
            self.incidents.add_timeline_event(
                incident,
                event_type="plan_cancelled",
                message=f"Remediation plan '{plan.title}' cancelled",
                actor_id=actor.id,
                data={"plan_id": str(plan.id)},
            )

        record_audit(
            self.db,
            action="remediation.plan_cancelled",
            entity_type="remediation_plan",
            entity_id=plan.id,
            description=f"Remediation plan '{plan.title}' cancelled",
            actor=actor,
            request=request,
        )
        self.db.commit()
        return RemediationPlanResponse.of(self._plan_or_404(actor, plan_id))

    # ---------------------------------------------------------------- helpers
    def _plan_or_404(self, actor: User, plan_id: uuid.UUID) -> RemediationPlan:
        plan = self.plans.get_for_org(actor.organization_id, plan_id)
        if plan is None:
            raise NotFoundError("Remediation plan not found.")
        return plan

    @staticmethod
    def _assert_operator(actor: User) -> None:
        if actor.role_names.isdisjoint(_OPERATOR_ROLES):
            raise PermissionDeniedError(
                "Only administrators and engineers can execute remediation actions."
            )


__all__ = [
    "RemediationService",
    "sync_plan_status",
]
