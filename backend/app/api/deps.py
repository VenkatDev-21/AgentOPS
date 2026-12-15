"""FastAPI dependencies: database session, current user and role guards.

Authorization is enforced here and in the service layer, never in the frontend.
Tenant isolation is applied by filtering every query on ``organization_id``;
``ensure_same_org`` provides a defensive check for direct object lookups.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import AuthenticationError, NotFoundError, PermissionDeniedError
from app.core.security import decode_access_token
from app.db.models.enums import RoleName
from app.db.models.identity import User
from app.db.session import get_db

DbSession = Annotated[Session, Depends(get_db)]

_bearer = HTTPBearer(
    auto_error=False,
    description="JWT access token obtained from POST /api/v1/auth/login",
)


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Authentication required.")

    payload = decode_access_token(credentials.credentials)

    try:
        user_id = uuid.UUID(payload.sub)
    except ValueError as exc:
        raise AuthenticationError("Invalid authentication token.") from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Account is unavailable.")
    if str(user.organization_id) != payload.org_id:
        raise AuthenticationError("Token does not match this account.")
    if (user.token_version or 0) != payload.ver:
        raise AuthenticationError("Session has been revoked. Please sign in again.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*names: str):
    """Dependency factory. Administrators always pass."""
    allowed = {str(name) for name in names} | {RoleName.ADMIN}

    def _dependency(user: CurrentUser) -> User:
        if not user.has_role(*allowed):
            raise PermissionDeniedError(
                f"This action requires one of the following roles: {', '.join(sorted(allowed))}."
            )
        return user

    return _dependency


AdminUser = Annotated[User, Depends(require_roles(RoleName.ADMIN))]
# Engineers and administrators may mutate operational data.
OperatorUser = Annotated[User, Depends(require_roles(RoleName.ENGINEER))]


def ensure_same_org(user: User, organization_id: uuid.UUID | None) -> None:
    """404 rather than 403 so cross-tenant probing reveals nothing."""
    if organization_id is None or organization_id != user.organization_id:
        raise NotFoundError("Resource not found.")
