"""User administration endpoints (admin-managed roles and activation)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import AdminUser, CurrentUser, DbSession
from app.core.errors import PermissionDeniedError
from app.db.models.enums import RoleName
from app.schemas.auth import CreateUserRequest, SetActiveRequest, UpdateRoleRequest, UserSummary
from app.schemas.common import Page
from app.services.user_service import UserService

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "",
    response_model=Page[UserSummary],
    summary="List users in the organization (administrators only)",
)
def list_users(
    actor: AdminUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=120)] = None,
    role: Annotated[str | None, Query(pattern="^(admin|engineer)$")] = None,
    is_active: bool | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> Page[UserSummary]:
    return UserService(db).list_users(
        actor, query=q, role=role, is_active=is_active, page=page, page_size=page_size
    )


@router.post(
    "",
    response_model=UserSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Create a teammate account (administrators only)",
)
def create_user(
    payload: CreateUserRequest, request: Request, actor: AdminUser, db: DbSession
) -> UserSummary:
    user = UserService(db).create_user(actor, payload, request)
    return UserSummary.from_user(user)


@router.patch("/{user_id}/role", response_model=UserSummary, summary="Change a user role")
def update_role(
    user_id: uuid.UUID,
    payload: UpdateRoleRequest,
    request: Request,
    actor: AdminUser,
    db: DbSession,
) -> UserSummary:
    target = UserService(db).update_role(actor, user_id, payload.role, request)
    return UserSummary.from_user(target)


@router.patch("/{user_id}/active", response_model=UserSummary, summary="Activate or deactivate")
def set_active(
    user_id: uuid.UUID,
    payload: SetActiveRequest,
    request: Request,
    actor: AdminUser,
    db: DbSession,
) -> UserSummary:
    target = UserService(db).set_active(actor, user_id, payload.is_active, request)
    return UserSummary.from_user(target)


@router.get("/assignable", response_model=list[UserSummary], summary="Engineers available for assignment")
def assignable_users(user: CurrentUser, db: DbSession) -> list[UserSummary]:
    if user.role_names.isdisjoint({RoleName.ADMIN, RoleName.ENGINEER}):
        raise PermissionDeniedError("Only administrators and developers can be assigned work.")
    service = UserService(db)
    page = service.list_users(user, is_active=True, page=1, page_size=200)
    return [item for item in page.items if {"admin", "engineer"} & set(item.roles)]
