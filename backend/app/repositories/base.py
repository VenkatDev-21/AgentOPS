"""Generic repository with pagination helpers.

Repositories are the only place that touches the ORM directly. Services call
repositories; routes call services. That separation keeps SQL out of HTTP code
and makes query logic unit-testable without a running server.
"""

from __future__ import annotations

import uuid
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.db.models.base import Base
from app.schemas.common import Page

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    model: type[ModelT]

    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------ read
    def get(self, entity_id: uuid.UUID | str) -> ModelT | None:
        return self.db.get(self.model, entity_id)

    def get_or_404(self, entity_id: uuid.UUID | str, message: str | None = None) -> ModelT:
        obj = self.get(entity_id)
        if obj is None:
            raise NotFoundError(message or f"{self.model.__name__} not found.")
        return obj

    def get_by(self, **filters: Any) -> ModelT | None:
        stmt = select(self.model).filter_by(**filters).limit(1)
        return self.db.execute(stmt).scalar_one_or_none()

    def count(self, stmt: Select[Any] | None = None) -> int:
        base = stmt if stmt is not None else select(self.model)
        return int(self.db.execute(select(func.count()).select_from(base.subquery())).scalar_one())

    def paginate(self, stmt: Select[Any], page: int, page_size: int) -> Page[ModelT]:
        """Execute ``stmt`` with pagination and return items plus total count."""
        page = max(1, page)
        page_size = min(max(1, page_size), 200)
        total = self.count(stmt)
        rows = self.db.execute(stmt.limit(page_size).offset((page - 1) * page_size)).scalars().all()
        return Page.build(list(rows), total, page, page_size)

    # ----------------------------------------------------------------- write
    def add(self, obj: ModelT) -> ModelT:
        self.db.add(obj)
        self.db.flush()
        return obj

    def add_all(self, objects: list[ModelT]) -> list[ModelT]:
        self.db.add_all(objects)
        self.db.flush()
        return objects

    def delete(self, obj: ModelT) -> None:
        self.db.delete(obj)
        self.db.flush()

    def refresh(self, obj: ModelT) -> ModelT:
        self.db.refresh(obj)
        return obj
