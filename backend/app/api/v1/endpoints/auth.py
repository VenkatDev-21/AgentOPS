"""Authentication endpoints: register, login, logout, profile."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.core.rate_limit import login_rate_limit, rate_limit
from app.core.security import MIN_PASSWORD_LENGTH
from app.db.models.identity import Organization
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    OrganizationSummary,
    RegisterRequest,
    TokenResponse,
    UpdateProfileRequest,
    UserSummary,
)
from app.schemas.common import MessageResponse
from app.services.auth_service import AuthService
from app.services.user_service import UserService

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account",
    dependencies=[Depends(rate_limit("register", 5, 300))],
)
def register(payload: RegisterRequest, request: Request, db: DbSession) -> TokenResponse:
    user, token, expires_at = AuthService(db).register(payload, request)
    return TokenResponse(
        access_token=token,
        expires_at=expires_at,
        user=UserSummary.from_user(user),
        organization=_organization_summary(db, user),
    )


def _organization_summary(db, user) -> OrganizationSummary | None:
    organization = db.get(Organization, user.organization_id)
    if organization is None:
        return None
    return OrganizationSummary(id=organization.id, name=organization.name, slug=organization.slug)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Sign in and obtain an access token",
    dependencies=[Depends(login_rate_limit)],
)
def login(payload: LoginRequest, request: Request, db: DbSession) -> TokenResponse:
    user, token, expires_at = AuthService(db).login(payload, request)
    return TokenResponse(
        access_token=token,
        expires_at=expires_at,
        user=UserSummary.from_user(user),
        organization=_organization_summary(db, user),
    )


@router.post("/logout", response_model=MessageResponse, summary="Revoke all sessions")
def logout(user: CurrentUser, request: Request, db: DbSession) -> MessageResponse:
    AuthService(db).logout(user, request)
    return MessageResponse(message="Signed out. All issued tokens have been revoked.")


@router.get("/me", response_model=UserSummary, summary="Current user profile")
def me(user: CurrentUser) -> UserSummary:
    return UserSummary.from_user(user)


@router.patch("/me", response_model=UserSummary, summary="Update the current profile")
def update_me(
    payload: UpdateProfileRequest, request: Request, user: CurrentUser, db: DbSession
) -> UserSummary:
    updated = UserService(db).update_profile(user, payload, request)
    return UserSummary.from_user(updated)


@router.post(
    "/change-password",
    response_model=TokenResponse,
    summary="Change password and receive a fresh token",
)
def change_password(
    payload: ChangePasswordRequest, request: Request, user: CurrentUser, db: DbSession
) -> TokenResponse:
    updated, token, expires_at = AuthService(db).change_password(user, payload, request)
    return TokenResponse(
        access_token=token,
        expires_at=expires_at,
        user=UserSummary.from_user(updated),
        organization=_organization_summary(db, updated),
    )


@router.get("/config", response_model=dict, summary="Non-secret client configuration")
def auth_config() -> dict:
    """Lets the UI show demo hints without hardcoding them in the bundle."""
    return {
        "demo_mode": settings.app_env != "production",
        "password_min_length": MIN_PASSWORD_LENGTH,
        "session_minutes": settings.access_token_expire_minutes,
    }
