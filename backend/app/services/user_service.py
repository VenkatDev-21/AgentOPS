"""User profile and user administration logic."""

from __future__ import annotations

import uuid

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError, UnprocessableError
from app.core.security import hash_password
from app.db.models.enums import RoleName
from app.db.models.identity import User
from app.repositories.users import UserRepository
from app.schemas.auth import CreateUserRequest, UpdateProfileRequest, UserSummary
from app.schemas.common import Page
from app.services.audit_service import record_audit
from app.services.organization_service import ROLE_DESCRIPTIONS, ensure_roles


class UserService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.users = UserRepository(db)

    def list_users(
        self,
        actor: User,
        *,
        query: str | None = None,
        role: str | None = None,
        is_active: bool | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[UserSummary]:
        result = self.users.search(
            organization_id=actor.organization_id,
            query=query,
            role=role,
            is_active=is_active,
            page=page,
            page_size=page_size,
        )
        return Page.build(
            [UserSummary.from_user(user) for user in result.items],
            result.total,
            result.page,
            result.page_size,
        )

    def create_user(
        self, actor: User, payload: CreateUserRequest, request: Request | None = None
    ) -> User:
        self.ensure_can_manage(actor)
        if self.users.get_by_email(actor.organization_id, payload.email) is not None:
            raise ConflictError("An account with this email already exists.")

        role = self.users.get_role(payload.role)
        if role is None:
            role = ensure_roles(self.db)[payload.role]

        user = User(
            organization_id=actor.organization_id,
            email=payload.email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            is_active=True,
            roles=[role],
        )
        self.db.add(user)
        self.db.flush()
        record_audit(
            self.db,
            action="user.created",
            entity_type="user",
            entity_id=user.id,
            description=f"Account created for {user.email} with role {role.name}",
            actor=actor,
            request=request,
            data={"target_email": user.email, "role": role.name},
        )
        self.db.commit()
        return user

    def update_profile(
        self, user: User, payload: UpdateProfileRequest, request: Request | None = None
    ) -> User:
        user.full_name = " ".join(payload.full_name.split())
        record_audit(
            self.db,
            action="user.profile_updated",
            entity_type="user",
            entity_id=user.id,
            description="Profile updated",
            actor=user,
            request=request,
        )
        self.db.commit()
        return user

    def update_role(
        self, actor: User, user_id: uuid.UUID, role_name: str, request: Request | None = None
    ) -> User:
        target = self._get_teammate(actor, user_id)
        if target.id == actor.id:
            raise ConflictError("You cannot change your own role.")
        if role_name not in ROLE_DESCRIPTIONS:
            raise UnprocessableError(
                "Role must be one of: " + ", ".join(sorted(ROLE_DESCRIPTIONS)) + "."
            )

        role = self.users.get_role(role_name)
        if role is None:
            role = ensure_roles(self.db)[role_name]

        if self._is_last_admin(target) and role.name != RoleName.ADMIN:
            raise ConflictError("At least one administrator must remain in the organization.")

        target.roles = [role]
        record_audit(
            self.db,
            action="user.role_changed",
            entity_type="user",
            entity_id=target.id,
            description=f"Role changed to {role_name}",
            actor=actor,
            request=request,
            data={"target_email": target.email, "new_role": role_name},
        )
        self.db.commit()
        return target

    def set_active(
        self, actor: User, user_id: uuid.UUID, is_active: bool, request: Request | None = None
    ) -> User:
        target = self._get_teammate(actor, user_id)
        if target.id == actor.id:
            raise ConflictError("You cannot deactivate your own account.")
        if not is_active and self._is_last_admin(target):
            raise ConflictError("At least one administrator must remain in the organization.")

        target.is_active = is_active
        if not is_active:
            target.token_version = (target.token_version or 0) + 1
        record_audit(
            self.db,
            action="user.activation_changed",
            entity_type="user",
            entity_id=target.id,
            description=f"Account {'activated' if is_active else 'deactivated'}",
            actor=actor,
            request=request,
            data={"target_email": target.email, "is_active": is_active},
        )
        self.db.commit()
        return target

    # ----------------------------------------------------------------- private
    def _get_teammate(self, actor: User, user_id: uuid.UUID) -> User:
        target = self.users.get(user_id)
        if target is None or target.organization_id != actor.organization_id:
            raise NotFoundError("User not found.")
        return target

    def _is_last_admin(self, user: User) -> bool:
        if not user.has_role(RoleName.ADMIN):
            return False
        admin_users = [
            candidate
            for candidate in self.users.search(
                organization_id=user.organization_id, role=RoleName.ADMIN, page=1, page_size=200
            ).items
            if candidate.is_active
        ]
        return len(admin_users) <= 1

    def ensure_can_manage(self, actor: User) -> None:
        if not actor.has_role(RoleName.ADMIN):
            raise PermissionDeniedError("Only administrators can manage users.")
