"""User and role queries."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models.identity import Role, User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    def __init__(self, db: Session) -> None:
        super().__init__(db)

    def get_by_email(self, organization_id: uuid.UUID, email: str) -> User | None:
        stmt = select(User).where(
            User.organization_id == organization_id,
            func.lower(User.email) == email.strip().lower(),
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def get_by_email_any_org(self, email: str) -> User | None:
        stmt = select(User).where(func.lower(User.email) == email.strip().lower())
        return self.db.execute(stmt).scalars().first()

    def get_all_by_email(self, email: str) -> list[User]:
        """Every account with this email, across all organizations.

        The same person may hold one account per organization; login must
        never silently pick one of these (audit finding F3).
        """
        stmt = select(User).where(func.lower(User.email) == email.strip().lower())
        return list(self.db.execute(stmt).scalars().all())

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        role: str | None = None,
        is_active: bool | None = None,
        page: int = 1,
        page_size: int = 20,
    ):
        stmt = select(User).where(User.organization_id == organization_id)
        if query:
            like = f"%{query.strip().lower()}%"
            stmt = stmt.where(
                or_(func.lower(User.email).like(like), func.lower(User.full_name).like(like))
            )
        if is_active is not None:
            stmt = stmt.where(User.is_active.is_(is_active))
        if role:
            stmt = stmt.join(User.roles).where(Role.name == role)
        stmt = stmt.order_by(User.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def by_ids(self, user_ids: set[uuid.UUID] | list[uuid.UUID]) -> list[User]:
        """Bulk lookup used to decorate lists without per-row queries."""
        if not user_ids:
            return []
        stmt = select(User).where(User.id.in_(list(user_ids)))
        return list(self.db.execute(stmt).scalars().all())

    def get_role(self, name: str) -> Role | None:
        return self.db.execute(select(Role).where(Role.name == name)).scalar_one_or_none()

    def count_users(self, organization_id: uuid.UUID) -> int:
        return int(
            self.db.execute(
                select(func.count(User.id)).where(User.organization_id == organization_id)
            ).scalar_one()
        )
