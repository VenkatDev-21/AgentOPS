"""Password hashing and JWT access tokens.

Passwords use Argon2id (via ``pwdlib``), which is the current OWASP
recommendation for new applications. Tokens are short-lived JWTs signed with
HS256; a per-user ``token_version`` allows "logout everywhere" by invalidating
all previously issued tokens.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash
from pydantic import BaseModel

from app.core.config import settings
from app.core.errors import AuthenticationError

_password_hash = PasswordHash.recommended()

# Deliberately small denylist of the passwords that show up first in breach lists.
_COMMON_PASSWORDS = {
    "password",
    "password123",
    "12345678",
    "123456789",
    "qwerty123",
    "admin123",
    "letmein123",
    "welcome123",
    "changeme",
}

MIN_PASSWORD_LENGTH = 10


class TokenPayload(BaseModel):
    sub: str
    org_id: str
    roles: list[str]
    ver: int
    jti: str
    iat: datetime
    exp: datetime
    type: str = "access"


class InviteTokenPayload(BaseModel):
    """Claims of a one-time organization invitation token."""

    sub: str  # invited email
    org_id: str
    role: str
    jti: str
    iat: datetime
    exp: datetime
    type: str = "invite"


# --------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hash.verify(password, password_hash)
    except Exception:
        # Malformed hash in the database must behave like a failed login.
        return False


def validate_password_strength(password: str) -> list[str]:
    """Return a list of human readable problems; empty means acceptable."""
    problems: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if not re.search(r"[A-Za-z]", password):
        problems.append("Password must contain at least one letter.")
    if not re.search(r"\d", password):
        problems.append("Password must contain at least one number.")
    if password.lower() in _COMMON_PASSWORDS:
        problems.append("Password is too common.")
    return problems


# ---------------------------------------------------------------------- tokens
def create_access_token(
    *,
    user_id: uuid.UUID,
    organization_id: uuid.UUID,
    roles: list[str],
    token_version: int,
    expires_minutes: int | None = None,
) -> tuple[str, datetime]:
    issued_at = datetime.now(UTC)
    expires_at = issued_at + timedelta(minutes=expires_minutes or settings.access_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "org_id": str(organization_id),
        "roles": roles,
        "ver": token_version,
        "jti": uuid.uuid4().hex,
        "iat": issued_at,
        "exp": expires_at,
        "type": "access",
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_at


def decode_access_token(token: str) -> TokenPayload:
    try:
        raw = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "sub", "jti"]},
        )
        payload = TokenPayload(**raw)
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Session expired. Please sign in again.") from exc
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid authentication token.") from exc

    if payload.type != "access":
        raise AuthenticationError("Invalid authentication token.")
    return payload


# --------------------------------------------------------------------- invites
def create_invite_token(
    *, email: str, organization_id: uuid.UUID, role: str, ttl_minutes: int
) -> tuple[str, datetime, str]:
    """Sign a one-time invitation. Returns ``(token, expires_at, jti)``; the
    caller persists the ``jti`` so redemption can be enforced as single-use."""
    issued_at = datetime.now(UTC)
    expires_at = issued_at + timedelta(minutes=ttl_minutes)
    jti = uuid.uuid4().hex
    token = jwt.encode(
        {
            "sub": email,
            "org_id": str(organization_id),
            "role": role,
            "jti": jti,
            "iat": issued_at,
            "exp": expires_at,
            "type": "invite",
        },
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    return token, expires_at, jti


def decode_invite_token(token: str) -> InviteTokenPayload:
    try:
        raw = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "sub", "jti"]},
        )
        payload = InviteTokenPayload(**raw)
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("This invitation has expired.") from exc
    except jwt.PyJWTError as exc:
        raise AuthenticationError("This invitation link is not valid.") from exc

    if payload.type != "invite":
        raise AuthenticationError("This invitation link is not valid.")
    return payload
