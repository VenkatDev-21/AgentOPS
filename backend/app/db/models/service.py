"""Service registry and service dependency graph."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import ServiceEnvironment, ServiceStatus

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.db.models.incident import Incident


class Service(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "services"
    __table_args__ = (UniqueConstraint("organization_id", "slug", name="uq_services_org_slug"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    environment: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ServiceEnvironment.PRODUCTION
    )
    # Health check target. Must be http(s) and pass the SSRF allow-list.
    endpoint: Mapped[str | None] = mapped_column(String(500))
    health_check_path: Mapped[str] = mapped_column(String(200), nullable=False, default="/health")
    owner_email: Mapped[str | None] = mapped_column(String(255))
    team: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=ServiceStatus.UNKNOWN)
    last_health_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_time_ms: Mapped[float | None] = mapped_column(Float)
    error_rate: Mapped[float | None] = mapped_column(Float, comment="Fraction between 0 and 1")
    uptime_percentage: Mapped[float | None] = mapped_column(Float)
    health_check_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tags: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    config: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    check_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)

    incidents: Mapped[list[Incident]] = relationship(back_populates="service")
    outgoing_dependencies: Mapped[list[ServiceDependency]] = relationship(
        foreign_keys="ServiceDependency.upstream_service_id",
        back_populates="upstream_service",
        cascade="all, delete-orphan",
    )
    incoming_dependencies: Mapped[list[ServiceDependency]] = relationship(
        foreign_keys="ServiceDependency.downstream_service_id",
        back_populates="downstream_service",
        cascade="all, delete-orphan",
    )


class ServiceDependency(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Directed edge: ``upstream`` depends on ``downstream``."""

    __tablename__ = "service_dependencies"
    __table_args__ = (
        UniqueConstraint(
            "upstream_service_id", "downstream_service_id", name="uq_service_dependency_edge"
        ),
    )

    upstream_service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), nullable=False, index=True
    )
    downstream_service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dependency_type: Mapped[str] = mapped_column(String(40), nullable=False, default="sync")
    is_critical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    upstream_service: Mapped[Service] = relationship(
        foreign_keys=[upstream_service_id], back_populates="outgoing_dependencies"
    )
    downstream_service: Mapped[Service] = relationship(
        foreign_keys=[downstream_service_id], back_populates="incoming_dependencies"
    )
