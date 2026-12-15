"""Remediation plan, approval and execution queries."""

from __future__ import annotations

import uuid

from sqlalchemy import case, select
from sqlalchemy.orm import selectinload

from app.db.models.enums import ApprovalStatus
from app.db.models.remediation import (
    ActionExecution,
    Approval,
    RemediationAction,
    RemediationPlan,
)
from app.repositories.base import BaseRepository


def _plan_options() -> tuple:
    """Eager-load what the API serialises, in one round trip per collection."""
    return (
        selectinload(RemediationPlan.actions).selectinload(RemediationAction.executions),
        selectinload(RemediationPlan.approvals),
    )


class RemediationPlanRepository(BaseRepository[RemediationPlan]):
    model = RemediationPlan

    def get_for_org(self, organization_id: uuid.UUID, plan_id: uuid.UUID) -> RemediationPlan | None:
        stmt = (
            select(RemediationPlan)
            .where(
                RemediationPlan.organization_id == organization_id,
                RemediationPlan.id == plan_id,
            )
            .options(*_plan_options())
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        incident_id: uuid.UUID | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ):
        stmt = (
            select(RemediationPlan)
            .where(RemediationPlan.organization_id == organization_id)
            .options(*_plan_options())
        )
        if incident_id is not None:
            stmt = stmt.where(RemediationPlan.incident_id == incident_id)
        if status:
            stmt = stmt.where(RemediationPlan.status == status)
        stmt = stmt.order_by(RemediationPlan.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def latest_for_incident(self, incident_id: uuid.UUID) -> RemediationPlan | None:
        stmt = (
            select(RemediationPlan)
            .where(RemediationPlan.incident_id == incident_id)
            .options(*_plan_options())
            .order_by(RemediationPlan.created_at.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalars().first()


class ApprovalRepository(BaseRepository[Approval]):
    model = Approval

    def get_for_org(self, organization_id: uuid.UUID, approval_id: uuid.UUID) -> Approval | None:
        stmt = (
            select(Approval)
            .where(Approval.organization_id == organization_id, Approval.id == approval_id)
            .options(
                selectinload(Approval.plan),
                selectinload(Approval.action),
            )
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        status: str | None = None,
        incident_id: uuid.UUID | None = None,
        page: int = 1,
        page_size: int = 25,
    ):
        stmt = (
            select(Approval)
            .where(Approval.organization_id == organization_id)
            .options(selectinload(Approval.plan), selectinload(Approval.action))
        )
        if status:
            stmt = stmt.where(Approval.status == status)
        if incident_id is not None:
            stmt = stmt.where(Approval.incident_id == incident_id)
        stmt = stmt.order_by(
            # Pending first so the approval queue looks like a queue.
            case((Approval.status == ApprovalStatus.PENDING, 0), else_=1),
            Approval.created_at.desc(),
        )
        return self.paginate(stmt, page, page_size)

    def pending_for_plan(self, plan_id: uuid.UUID) -> list[Approval]:
        stmt = select(Approval).where(
            Approval.plan_id == plan_id, Approval.status == ApprovalStatus.PENDING
        )
        return list(self.db.execute(stmt).scalars())

    def expired_open(self, organization_id: uuid.UUID) -> list[Approval]:
        """Pending approvals whose deadline has passed (swept lazily on read)."""
        stmt = select(Approval).where(
            Approval.organization_id == organization_id,
            Approval.status == ApprovalStatus.PENDING,
            Approval.expires_at.is_not(None),
        )
        return list(self.db.execute(stmt).scalars())

    def pending_count(self, organization_id: uuid.UUID) -> int:
        stmt = select(Approval).where(
            Approval.organization_id == organization_id,
            Approval.status == ApprovalStatus.PENDING,
        )
        return self.count(stmt)


class ExecutionRepository(BaseRepository[ActionExecution]):
    model = ActionExecution

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        incident_id: uuid.UUID | None = None,
        plan_id: uuid.UUID | None = None,
        page: int = 1,
        page_size: int = 50,
    ):
        stmt = (
            select(ActionExecution)
            .join(RemediationPlan, RemediationPlan.id == ActionExecution.plan_id)
            .where(RemediationPlan.organization_id == organization_id)
        )
        if incident_id is not None:
            stmt = stmt.where(ActionExecution.incident_id == incident_id)
        if plan_id is not None:
            stmt = stmt.where(ActionExecution.plan_id == plan_id)
        stmt = stmt.order_by(ActionExecution.started_at.desc())
        return self.paginate(stmt, page, page_size)

    def list_for_plan(self, plan_id: uuid.UUID) -> list[ActionExecution]:
        stmt = (
            select(ActionExecution)
            .where(ActionExecution.plan_id == plan_id)
            .order_by(ActionExecution.started_at)
        )
        return list(self.db.execute(stmt).scalars())

    def list_for_incident(self, incident_id: uuid.UUID) -> list[ActionExecution]:
        stmt = (
            select(ActionExecution)
            .where(ActionExecution.incident_id == incident_id)
            .order_by(ActionExecution.started_at)
        )
        return list(self.db.execute(stmt).scalars())
