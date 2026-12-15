"""Queries for generated incident reports."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select

from app.db.models.report import IncidentReport
from app.repositories.base import BaseRepository


class ReportRepository(BaseRepository[IncidentReport]):
    model = IncidentReport

    def get_for_org(
        self, organization_id: uuid.UUID, report_id: uuid.UUID
    ) -> IncidentReport | None:
        stmt = select(IncidentReport).where(
            IncidentReport.organization_id == organization_id,
            IncidentReport.id == report_id,
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        incident_id: uuid.UUID | None = None,
        report_type: str | None = None,
        status: str | None = None,
        query: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ):
        stmt = select(IncidentReport).where(
            IncidentReport.organization_id == organization_id
        )
        if incident_id is not None:
            stmt = stmt.where(IncidentReport.incident_id == incident_id)
        if report_type:
            stmt = stmt.where(IncidentReport.report_type == report_type)
        if status:
            stmt = stmt.where(IncidentReport.status == status)
        if query:
            term = f"%{query.strip()}%"
            stmt = stmt.where(
                or_(IncidentReport.title.ilike(term), IncidentReport.summary.ilike(term))
            )
        stmt = stmt.order_by(IncidentReport.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def latest_for_incident(self, incident_id: uuid.UUID) -> IncidentReport | None:
        stmt = (
            select(IncidentReport)
            .where(IncidentReport.incident_id == incident_id)
            .order_by(IncidentReport.version.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalars().first()

    def next_version(self, incident_id: uuid.UUID) -> int:
        current = self.db.execute(
            select(func.coalesce(func.max(IncidentReport.version), 0)).where(
                IncidentReport.incident_id == incident_id
            )
        ).scalar_one()
        return int(current or 0) + 1


__all__ = ["ReportRepository"]
