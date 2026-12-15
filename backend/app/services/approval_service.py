"""Human approval decisions.

The approval gate is the only place where a human authorises a sensitive
action. This service enforces, server-side:

1. **Role** — ``required_role`` (engineer) or admin; viewers can never decide.
2. **State** — only a ``pending`` approval can be decided once; decisions are
   immutable afterwards.
3. **Expiry** — approvals older than their deadline become ``expired`` and can
   no longer authorise anything.
4. **Resume** — once nothing is pending, the paused investigation run is resumed
   from its checkpoint so the remaining agents can execute and verify.
"""

from __future__ import annotations

import uuid

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.core.logging import get_logger
from app.core.timeutils import utcnow
from app.db.models.agent import AgentRun
from app.db.models.enums import (
    ActionStatus,
    AgentRunStatus,
    ApprovalStatus,
)
from app.db.models.identity import User
from app.db.models.incident import Incident
from app.db.models.remediation import Approval
from app.repositories.incidents import IncidentRepository
from app.repositories.remediation import ApprovalRepository
from app.schemas.common import Page
from app.schemas.remediation import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalListItem,
    ApprovalQueueSummary,
    ApprovalResponse,
    is_expired,
)
from app.services.audit_service import record_audit
from app.services.investigation_service import InvestigationService
from app.services.remediation_service import sync_plan_status

logger = get_logger(__name__)

_DECISION_STATUS = {
    "approved": ApprovalStatus.APPROVED,
    "rejected": ApprovalStatus.REJECTED,
    "changes_requested": ApprovalStatus.CHANGES_REQUESTED,
}


class ApprovalService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.approvals = ApprovalRepository(db)
        self.incidents = IncidentRepository(db)

    # ------------------------------------------------------------------- reads
    def list_approvals(
        self,
        actor: User,
        *,
        status: str | None = None,
        incident_id: uuid.UUID | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> Page[ApprovalListItem]:
        result = self.approvals.search(
            organization_id=actor.organization_id,
            status=status,
            incident_id=incident_id,
            page=page,
            page_size=page_size,
        )
        context = self._incident_context(actor, result.items)
        items = [
            ApprovalListItem.with_context(
                approval,
                incident_reference=context.get(approval.incident_id, (None, None, None))[0],
                incident_title=context.get(approval.incident_id, (None, None, None))[1],
                incident_severity=context.get(approval.incident_id, (None, None, None))[2],
            )
            for approval in result.items
        ]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_approval(self, actor: User, approval_id: uuid.UUID) -> ApprovalListItem:
        approval = self._get_or_404(actor, approval_id)
        context = self._incident_context(actor, [approval])
        reference, title, severity = context.get(approval.incident_id, (None, None, None))
        return ApprovalListItem.with_context(
            approval,
            incident_reference=reference,
            incident_title=title,
            incident_severity=severity,
        )

    def queue_summary(self, actor: User) -> ApprovalQueueSummary:
        rows = self.approvals.search(
            organization_id=actor.organization_id,
            status=ApprovalStatus.PENDING,
            page=1,
            page_size=200,
        )
        overdue = sum(1 for approval in rows.items if is_expired(approval))
        return ApprovalQueueSummary(pending=rows.total, overdue=overdue)

    # ----------------------------------------------------------------- decisions
    def decide(
        self,
        actor: User,
        approval_id: uuid.UUID,
        payload: ApprovalDecisionRequest,
        request: Request | None = None,
    ) -> ApprovalDecisionResponse:
        approval = self._get_or_404(actor, approval_id)

        if approval.status != ApprovalStatus.PENDING:
            raise ConflictError(
                f"This approval is already '{approval.status}' and cannot change.",
                details={"status": str(approval.status)},
            )
        if is_expired(approval):
            self._expire(approval)
            self.db.commit()
            raise ConflictError("This approval request has expired. Start a new run to re-plan.")
        self._assert_can_decide(actor, approval)

        target = _DECISION_STATUS[payload.decision]
        now = utcnow()
        approval.status = target
        approval.decided_by_id = actor.id
        approval.decided_at = now
        approval.decision_comment = (payload.comment or "").strip()[:2000] or None

        action = approval.action
        if action is not None:
            if target == ApprovalStatus.APPROVED:
                action.status = ActionStatus.APPROVED
            elif target == ApprovalStatus.REJECTED:
                action.status = ActionStatus.REJECTED
            else:
                # Changes requested: the action stays unapproved pending a revision.
                action.status = ActionStatus.PENDING

        plan = approval.plan
        if plan is not None:
            sync_plan_status(self.db, plan)

        incident = self.db.get(Incident, approval.incident_id)
        if incident is not None:
            self.incidents.add_timeline_event(
                incident,
                event_type="approval_decided",
                message=(
                    f"Approval {payload.decision} by {actor.full_name}"
                    + (f" — {approval.decision_comment}" if approval.decision_comment else "")
                ),
                actor_id=actor.id,
                data={
                    "approval_id": str(approval.id),
                    "action_id": str(approval.action_id) if approval.action_id else None,
                    "decision": payload.decision,
                },
            )

        record_audit(
            self.db,
            action=f"approval.{payload.decision}",
            entity_type="approval",
            entity_id=approval.id,
            description=f"Action approval {payload.decision}",
            actor=actor,
            request=request,
            data={
                "action_id": str(approval.action_id) if approval.action_id else None,
                "incident_id": str(approval.incident_id),
            },
        )
        self.db.commit()

        pending = len(self.approvals.pending_for_plan(approval.plan_id))
        response = ApprovalDecisionResponse(
            approval=ApprovalResponse.of(approval),
            plan_status=str(plan.status) if plan is not None else None,
            pending_approvals=pending,
        )
        if payload.auto_resume and pending == 0 and payload.decision != "changes_requested":
            self._resume_if_waiting(actor, approval, request, response)
        return response

    # ----------------------------------------------------------------- helpers
    def _resume_if_waiting(
        self,
        actor: User,
        approval: Approval,
        request: Request | None,
        response: ApprovalDecisionResponse,
    ) -> None:
        plan = approval.plan
        run_id = plan.agent_run_id if plan is not None else None
        if run_id is None:
            run_id = self.db.execute(
                select(AgentRun.id)
                .where(AgentRun.incident_id == approval.incident_id)
                .order_by(AgentRun.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
        if run_id is None:
            return

        run = self.db.get(AgentRun, run_id)
        if run is None or run.status != AgentRunStatus.WAITING_APPROVAL:
            response.run_status = str(run.status) if run is not None else None
            return

        try:
            resumed = InvestigationService(self.db).resume(actor, run.id, request=request)
            response.resumed_run_id = run.id
            response.run_status = str(resumed.status)
        except Exception as exc:  # noqa: BLE001 - the decision itself is committed
            logger.exception(
                "approval_auto_resume_failed",
                extra={"ctx": {"run_id": str(run.id), "approval_id": str(approval.id)}},
            )
            self.db.rollback()
            response.resume_error = str(exc)[:300]
            fresh = self.db.get(AgentRun, run.id)
            response.run_status = str(fresh.status) if fresh is not None else None

    def _expire(self, approval: Approval) -> None:
        approval.status = ApprovalStatus.EXPIRED
        if approval.action is not None and approval.action.status in {
            ActionStatus.PENDING,
            ActionStatus.AWAITING_APPROVAL,
        }:
            approval.action.status = ActionStatus.REJECTED
        if approval.plan is not None:
            sync_plan_status(self.db, approval.plan)
        incident = self.db.get(Incident, approval.incident_id)
        if incident is not None:
            self.incidents.add_timeline_event(
                incident,
                event_type="approval_expired",
                message="A remediation approval expired without a decision",
                data={"approval_id": str(approval.id)},
            )
        record_audit(
            self.db,
            action="approval.expired",
            entity_type="approval",
            entity_id=approval.id,
            description="Approval expired",
            organization_id=approval.organization_id,
        )

    def _assert_can_decide(self, actor: User, approval: Approval) -> None:
        required = (approval.required_role or "engineer").lower()
        allowed = {"admin"} if required == "admin" else {"engineer", "admin"}
        if actor.role_names.isdisjoint(allowed):
            raise PermissionDeniedError(
                "This approval requires the "
                f"'{required}' role. Your role is: {', '.join(sorted(actor.role_names)) or 'none'}."
            )

    def _get_or_404(self, actor: User, approval_id: uuid.UUID) -> Approval:
        approval = self.approvals.get_for_org(actor.organization_id, approval_id)
        if approval is None:
            raise NotFoundError("Approval not found.")
        return approval

    def _incident_context(
        self, actor: User, approvals: list[Approval]
    ) -> dict[uuid.UUID, tuple[str | None, str | None, str | None]]:
        incident_ids = {approval.incident_id for approval in approvals}
        if not incident_ids:
            return {}
        rows = self.db.execute(
            select(Incident.id, Incident.reference, Incident.title, Incident.severity).where(
                Incident.organization_id == actor.organization_id,
                Incident.id.in_(incident_ids),
            )
        ).all()
        return {row[0]: (row[1], row[2], row[3]) for row in rows}


__all__ = ["ApprovalService"]
