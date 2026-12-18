"""Authentication request/response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import MIN_PASSWORD_LENGTH, validate_password_strength
from app.db.models.identity import User


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=128,
        json_schema_extra={"format": "password"},
    )
    # Optional single-use invitation token (finding F3). When present, the new
    # account joins the invited organization with the invited role instead of
    # the default organization, and the email must match the invitation.
    invite_token: str | None = Field(default=None, max_length=4000)

    @field_validator("full_name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Full name must contain at least 2 characters.")
        return cleaned

    @field_validator("password")
    @classmethod
    def _strong_password(cls, value: str) -> str:
        problems = validate_password_strength(value)
        if problems:
            raise ValueError(" ".join(problems))
        return value

    @field_validator("email")
    @classmethod
    def _lower_email(cls, value: str) -> str:
        return value.strip().lower()


class CreateUserRequest(RegisterRequest):
    """Admin-side account creation: same rules as self-registration plus a role."""

    role: str = Field(default="engineer", pattern="^(admin|engineer)$")


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    # Optional organization slug. Required whenever the email belongs to more
    # than one organization; ambiguous logins are refused, never guessed.
    organization: str | None = Field(default=None, max_length=80)

    @field_validator("email")
    @classmethod
    def _lower_email(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("organization")
    @classmethod
    def _clean_organization(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None


class OrganizationSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str


class OrganizationProvisionRequest(BaseModel):
    """Create a new organization; the caller becomes its administrator."""

    name: str = Field(min_length=2, max_length=80)
    # Password for the caller's new administrator account in this organization.
    password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=128,
        json_schema_extra={"format": "password"},
    )

    @field_validator("password")
    @classmethod
    def _strong_password(cls, value: str) -> str:
        problems = validate_password_strength(value)
        if problems:
            raise ValueError(" ".join(problems))
        return value


class ProvisionedOrganizationResponse(BaseModel):
    organization: OrganizationSummary
    admin_email: str
    note: str


class InviteCreate(BaseModel):
    email: EmailStr
    role: str = Field(pattern="^(admin|engineer)$")

    @field_validator("email")
    @classmethod
    def _lower_email(cls, value: str) -> str:
        return value.strip().lower()


class InviteCreatedResponse(BaseModel):
    """The one-time token is returned exactly once, at creation time."""

    id: uuid.UUID
    email: str
    role: str
    token: str
    expires_at: datetime


class InviteSummary(BaseModel):
    """Pending invitation metadata; never includes the secret token."""

    id: uuid.UUID
    email: str
    role: str
    expires_at: datetime
    created_at: datetime


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    roles: list[str]
    is_active: bool
    organization_id: uuid.UUID
    created_at: datetime
    last_login_at: datetime | None = None

    @classmethod
    def from_user(cls, user: User) -> UserSummary:
        return cls(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            roles=sorted(user.role_names),
            is_active=user.is_active,
            organization_id=user.organization_id,
            created_at=user.created_at,
            last_login_at=user.last_login_at,
        )


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserSummary
    organization: OrganizationSummary | None = None


class UpdateProfileRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _strong_password(cls, value: str) -> str:
        problems = validate_password_strength(value)
        if problems:
            raise ValueError(" ".join(problems))
        return value


class UpdateRoleRequest(BaseModel):
    role: str = Field(pattern="^(admin|engineer)$")


class SetActiveRequest(BaseModel):
    is_active: bool
