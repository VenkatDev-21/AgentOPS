"""Log source and log event queries."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select

from app.db.models.log import LogEvent, LogSource
from app.repositories.base import BaseRepository


class LogSourceRepository(BaseRepository[LogSource]):
    model = LogSource

    def get_for_org(self, organization_id: uuid.UUID, source_id: uuid.UUID) -> LogSource | None:
        stmt = select(LogSource).where(
            LogSource.organization_id == organization_id, LogSource.id == source_id
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def search(self, *, organization_id: uuid.UUID, page: int = 1, page_size: int = 50):
        stmt = (
            select(LogSource)
            .where(LogSource.organization_id == organization_id)
            .order_by(LogSource.created_at.desc())
        )
        return self.paginate(stmt, page, page_size)


class LogEventRepository(BaseRepository[LogEvent]):
    model = LogEvent

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        level: list[str] | None = None,
        service_name: str | None = None,
        log_source_id: uuid.UUID | None = None,
        incident_id: uuid.UUID | None = None,
        correlation_id: str | None = None,
        time_from: datetime | None = None,
        time_to: datetime | None = None,
        order: str = "desc",
        page: int = 1,
        page_size: int = 50,
    ):
        stmt = select(LogEvent).where(LogEvent.organization_id == organization_id)
        if query:
            like = f"%{query.strip().lower()}%"
            stmt = stmt.where(func.lower(LogEvent.search_text).like(like))
        if level:
            stmt = stmt.where(LogEvent.level.in_(level))
        if service_name:
            stmt = stmt.where(LogEvent.service_name == service_name)
        if log_source_id:
            stmt = stmt.where(LogEvent.log_source_id == log_source_id)
        if incident_id:
            stmt = stmt.where(LogEvent.incident_id == incident_id)
        if correlation_id:
            stmt = stmt.where(LogEvent.correlation_id == correlation_id)
        if time_from:
            stmt = stmt.where(LogEvent.timestamp >= time_from)
        if time_to:
            stmt = stmt.where(LogEvent.timestamp <= time_to)
        stmt = stmt.order_by(
            LogEvent.timestamp.asc() if order == "asc" else LogEvent.timestamp.desc()
        )
        return self.paginate(stmt, page, page_size)

    def level_counts(self, organization_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(LogEvent.level, func.count(LogEvent.id))
            .where(LogEvent.organization_id == organization_id)
            .group_by(LogEvent.level)
        )
        return {level: int(count) for level, count in self.db.execute(stmt).all()}

    def top_services(self, organization_id: uuid.UUID, limit: int = 5) -> list[dict]:
        stmt = (
            select(LogEvent.service_name, func.count(LogEvent.id).label("total"))
            .where(
                LogEvent.organization_id == organization_id,
                LogEvent.service_name.is_not(None),
            )
            .group_by(LogEvent.service_name)
            .order_by(func.count(LogEvent.id).desc())
            .limit(limit)
        )
        return [{"service": row[0], "count": int(row[1])} for row in self.db.execute(stmt).all()]

    def top_patterns(self, organization_id: uuid.UUID, limit: int = 5) -> list[dict]:
        stmt = (
            select(
                LogEvent.fingerprint,
                func.min(LogEvent.message).label("sample"),
                func.count(LogEvent.id).label("total"),
            )
            .where(LogEvent.organization_id == organization_id)
            .group_by(LogEvent.fingerprint)
            .order_by(func.count(LogEvent.id).desc())
            .limit(limit)
        )
        return [
            {"fingerprint": row[0], "sample": row[1], "count": int(row[2])}
            for row in self.db.execute(stmt).all()
        ]

    def distinct_services(self, organization_id: uuid.UUID) -> list[str]:
        stmt = (
            select(LogEvent.service_name)
            .where(
                LogEvent.organization_id == organization_id,
                LogEvent.service_name.is_not(None),
            )
            .distinct()
            .order_by(LogEvent.service_name)
        )
        return list(self.db.execute(stmt).scalars().all())
