"""Agent run and evidence queries."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db.models.agent import AgentRun
from app.db.models.enums import AgentRunStatus
from app.repositories.base import BaseRepository

_ACTIVE_STATUSES = (
    AgentRunStatus.PENDING,
    AgentRunStatus.RUNNING,
    AgentRunStatus.WAITING_APPROVAL,
)


class AgentRunRepository(BaseRepository[AgentRun]):
    model = AgentRun

    def get_for_org(self, organization_id: uuid.UUID, run_id: uuid.UUID) -> AgentRun | None:
        stmt = (
            select(AgentRun)
            .where(AgentRun.organization_id == organization_id, AgentRun.id == run_id)
            .options(selectinload(AgentRun.steps), selectinload(AgentRun.evidence))
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def active_for_incident(self, incident_id: uuid.UUID) -> AgentRun | None:
        stmt = (
            select(AgentRun)
            .where(
                AgentRun.incident_id == incident_id,
                AgentRun.status.in_([str(status) for status in _ACTIVE_STATUSES]),
            )
            .order_by(AgentRun.created_at.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalars().first()

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        incident_id: uuid.UUID | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ):
        stmt = select(AgentRun).where(AgentRun.organization_id == organization_id)
        if incident_id is not None:
            stmt = stmt.where(AgentRun.incident_id == incident_id)
        if status:
            stmt = stmt.where(AgentRun.status == status)
        stmt = stmt.order_by(AgentRun.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def latest_for_incident(self, incident_id: uuid.UUID) -> AgentRun | None:
        stmt = (
            select(AgentRun)
            .where(AgentRun.incident_id == incident_id)
            .order_by(AgentRun.created_at.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalars().first()
