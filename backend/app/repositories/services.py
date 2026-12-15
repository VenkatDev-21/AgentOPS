"""Service registry and dependency queries."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db.models.enums import ACTIVE_INCIDENT_STATUSES, ServiceStatus
from app.db.models.incident import Incident
from app.db.models.service import Service, ServiceDependency
from app.repositories.base import BaseRepository


class ServiceRepository(BaseRepository[Service]):
    model = Service

    def __init__(self, db: Session) -> None:
        super().__init__(db)

    def get_for_org(self, organization_id: uuid.UUID, service_id: uuid.UUID) -> Service | None:
        stmt = select(Service).where(
            Service.organization_id == organization_id, Service.id == service_id
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def get_by_slug(self, organization_id: uuid.UUID, slug: str) -> Service | None:
        stmt = select(Service).where(Service.organization_id == organization_id, Service.slug == slug)
        return self.db.execute(stmt).scalar_one_or_none()

    def list_for_org(self, organization_id: uuid.UUID) -> list[Service]:
        stmt = (
            select(Service)
            .where(Service.organization_id == organization_id)
            .order_by(Service.name)
        )
        return list(self.db.execute(stmt).scalars().all())

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        status: str | None = None,
        environment: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ):
        stmt = select(Service).where(Service.organization_id == organization_id)
        if query:
            like = f"%{query.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Service.name).like(like),
                    func.lower(Service.slug).like(like),
                    func.lower(Service.description).like(like),
                )
            )
        if status:
            stmt = stmt.where(Service.status == status)
        if environment:
            stmt = stmt.where(Service.environment == environment)
        stmt = stmt.order_by(Service.name)
        return self.paginate(stmt, page, page_size)

    def open_incident_counts(self, organization_id: uuid.UUID) -> dict[uuid.UUID, int]:
        stmt = (
            select(Incident.service_id, func.count(Incident.id))
            .where(
                Incident.organization_id == organization_id,
                Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
                Incident.service_id.is_not(None),
            )
            .group_by(Incident.service_id)
        )
        return {row[0]: int(row[1]) for row in self.db.execute(stmt).all()}

    def status_counts(self, organization_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(Service.status, func.count(Service.id))
            .where(Service.organization_id == organization_id)
            .group_by(Service.status)
        )
        counts = {status: 0 for status in ServiceStatus}
        for status_value, count in self.db.execute(stmt).all():
            counts[status_value] = int(count)
        return counts


class DependencyRepository(BaseRepository[ServiceDependency]):
    model = ServiceDependency

    def __init__(self, db: Session) -> None:
        super().__init__(db)

    def list_for_org(self, organization_id: uuid.UUID) -> list[ServiceDependency]:
        stmt = (
            select(ServiceDependency)
            .join(Service, ServiceDependency.upstream_service_id == Service.id)
            .where(Service.organization_id == organization_id)
            .options(
                selectinload(ServiceDependency.upstream_service),
                selectinload(ServiceDependency.downstream_service),
            )
            .order_by(ServiceDependency.created_at)
        )
        return list(self.db.execute(stmt).scalars().all())

    def find_edge(
        self, upstream_id: uuid.UUID, downstream_id: uuid.UUID
    ) -> ServiceDependency | None:
        stmt = select(ServiceDependency).where(
            ServiceDependency.upstream_service_id == upstream_id,
            ServiceDependency.downstream_service_id == downstream_id,
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def edges_from(self, service_id: uuid.UUID) -> list[ServiceDependency]:
        stmt = select(ServiceDependency).where(ServiceDependency.upstream_service_id == service_id)
        return list(self.db.execute(stmt).scalars().all())
