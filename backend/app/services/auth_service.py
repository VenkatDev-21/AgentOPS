"""Authentication business logic."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import (
    AuthenticationError,
    ConflictError,
    ServiceUnavailableError,
    UnprocessableError,
)
from app.core.security import (
    create_access_token,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.core.timeutils import ensure_utc, utcnow
from app.db.models.enums import RoleName
from app.db.models.identity import Organization, User
from app.repositories.users import UserRepository
from app.schemas.auth import ChangePasswordRequest, LoginRequest, RegisterRequest
from app.services.audit_service import record_audit
from app.services.invite_service import consume_invite, redeem_invite
from app.services.organization_service import (
    ensure_roles,
    get_or_create_default_organization,
    get_organization_by_slug,
)


class AuthService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.users = UserRepository(db)

    # ------------------------------------------------------------------ public
    def register(
        self, payload: RegisterRequest, request: Request | None = None
    ) -> tuple[User, str, datetime]:
        roles = ensure_roles(self.db)
        invite = None
        if payload.invite_token:
            # The invitation decides organization and role; the registration
            # email must match the invited address exactly (finding F3).
            invite = redeem_invite(self.db, payload.invite_token, payload.email)
            organization = self.db.get(Organization, invite.organization_id)
            if organization is None or not organization.is_active:
                raise AuthenticationError("This invitation is no longer valid.")
            role_name: str = invite.role
            if role_name not in roles:
                # Invitations issued for a role that has since been retired cannot
                # be redeemed; ask for a new one.
                raise UnprocessableError(
                    "This invitation was issued for a role that is no longer available. "
                    "Ask an administrator for a new invitation."
                )
        else:
            # Without an invitation this is an unattended signup. In production
            # it would hand a working developer account in the default
            # organization to any anonymous caller, so it is refused unless the
            # operator opted in. Development and test keep the convenience.
            if settings.is_production and not settings.allow_public_registration:
                raise ServiceUnavailableError(
                    "Self-service registration is disabled on this deployment. "
                    "Ask an administrator for an invitation."
                )
            organization = get_or_create_default_organization(self.db)
            role_name = RoleName.ENGINEER

        if self.users.get_by_email(organization.id, payload.email) is not None:
            raise ConflictError("An account with this email already exists.")

        user = User(
            organization_id=organization.id,
            email=payload.email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            is_active=True,
            roles=[roles[role_name]],
        )
        self.db.add(user)
        self.db.flush()

        record_audit(
            self.db,
            action="auth.register",
            entity_type="user",
            entity_id=user.id,
            description=f"New account created for {user.email}",
            actor=user,
            request=request,
            data={"organization": organization.slug, "invited": invite is not None},
        )
        if invite is not None:
            consume_invite(self.db, invite)
            record_audit(
                self.db,
                action="org.invite_accepted",
                entity_type="organization",
                entity_id=organization.id,
                description=f"Invitation accepted by {user.email} as {invite.role}",
                actor=user,
                request=request,
            )
        self.db.commit()
        return self._issue_token(user)

    def login(self, payload: LoginRequest, request: Request | None = None) -> tuple[User, str, datetime]:
        now = utcnow()
        candidates = self.users.get_all_by_email(payload.email)

        if payload.organization:
            # The caller picked an organization explicitly. A miss is reported
            # with the same generic message as any other failed login so that
            # organization existence is never revealed (finding F3).
            organization = get_organization_by_slug(self.db, payload.organization)
            user = None
            if organization is not None:
                user = next(
                    (candidate for candidate in candidates if candidate.organization_id == organization.id),
                    None,
                )
            if user is None:
                self._audit_unknown_login(payload.email, request)
                raise AuthenticationError("Invalid email or password.")
        elif len(candidates) > 1:
            # Never silently resolve an ambiguous account (finding F3).
            raise ConflictError(
                "This email is a member of more than one organization. Repeat the "
                "sign-in with the 'organization' field set to one of the listed slugs.",
                details={"organizations": self._organization_options(candidates)},
            )
        elif candidates:
            user = candidates[0]
        else:
            self._audit_unknown_login(payload.email, request)
            raise AuthenticationError("Invalid email or password.")

        locked_until = ensure_utc(user.locked_until)
        if locked_until is not None and locked_until > now:
            remaining = max(1, int((locked_until - now).total_seconds() // 60) + 1)
            raise AuthenticationError(
                f"Account temporarily locked after repeated failures. Try again in {remaining} minute(s)."
            )

        if not verify_password(payload.password, user.password_hash):
            self._register_failed_attempt(user, now)
            record_audit(
                self.db,
                action="auth.login_failed",
                entity_type="user",
                entity_id=user.id,
                description="Wrong password",
                actor_label=user.email,
                request=request,
            )
            self.db.commit()
            raise AuthenticationError("Invalid email or password.")

        if not user.is_active:
            raise AuthenticationError("This account has been deactivated. Contact an administrator.")

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now
        record_audit(
            self.db,
            action="auth.login",
            entity_type="user",
            entity_id=user.id,
            description="Successful login",
            actor=user,
            request=request,
        )
        self.db.commit()
        return self._issue_token(user)

    def logout(self, user: User, request: Request | None = None) -> None:
        """Invalidate every token issued to the user so far."""
        user.token_version = (user.token_version or 0) + 1
        record_audit(
            self.db,
            action="auth.logout",
            entity_type="user",
            entity_id=user.id,
            description="User signed out (all sessions revoked)",
            actor=user,
            request=request,
        )
        self.db.commit()

    def change_password(
        self, user: User, payload: ChangePasswordRequest, request: Request | None = None
    ) -> tuple[User, str, datetime]:
        if not verify_password(payload.current_password, user.password_hash):
            raise AuthenticationError("Current password is incorrect.")
        problems = validate_password_strength(payload.new_password)
        if problems:
            raise ConflictError(" ".join(problems))
        user.password_hash = hash_password(payload.new_password)
        user.token_version = (user.token_version or 0) + 1
        record_audit(
            self.db,
            action="auth.password_changed",
            entity_type="user",
            entity_id=user.id,
            description="Password changed",
            actor=user,
            request=request,
        )
        self.db.commit()
        return self._issue_token(user)

    # ----------------------------------------------------------------- private
    def _audit_unknown_login(self, email: str, request: Request | None) -> None:
        """Audit an attempted login with no matching account or organization."""
        organization = get_or_create_default_organization(self.db)
        record_audit(
            self.db,
            action="auth.login_failed",
            organization_id=organization.id,
            actor_label=email,
            description="Login attempt for an unknown email address or organization",
            request=request,
        )
        self.db.commit()

    def _organization_options(self, users: list[User]) -> list[dict[str, str]]:
        """Slugs the client can offer after an ambiguous-login conflict."""
        options: list[dict[str, str]] = []
        for candidate in users:
            organization = self.db.get(Organization, candidate.organization_id)
            if organization is not None:
                options.append({"slug": organization.slug, "name": organization.name})
        return sorted(options, key=lambda item: item["slug"])

    def _issue_token(self, user: User) -> tuple[User, str, datetime]:
        token, expires_at = create_access_token(
            user_id=user.id,
            organization_id=user.organization_id,
            roles=sorted(user.role_names),
            token_version=user.token_version or 0,
        )
        return user, token, expires_at

    def _register_failed_attempt(self, user: User, now: datetime) -> None:
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        if user.failed_login_attempts >= settings.login_max_failed_attempts:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_login_attempts = 0
