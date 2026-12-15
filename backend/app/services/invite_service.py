"""Single-use organization invitations (audit finding F3).

An invitation is a signed JWT whose ``jti`` is persisted in
``organization_invites``. Redemption is therefore one-time even across
processes: the row is marked consumed and the token can never be replayed.
The token binds the organization, the exact email address and the role; the
registration endpoint enforces all three.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AuthenticationError, ConflictError, NotFoundError
from app.core.security import create_invite_token, decode_invite_token
from app.core.timeutils import ensure_utc, utcnow
from app.db.models.identity import OrganizationInvite, User


def create_invite(
    db: Session,
    *,
    organization_id: uuid.UUID,
    email: str,
    role: str,
    created_by: User,
) -> tuple[OrganizationInvite, str]:
    """Create a pending invitation and return ``(row, token)``.

    The token is returned exactly once — it is not stored and cannot be
    retrieved later, so listing shows only metadata.
    """
    normalized = email.strip().lower()
    existing = db.execute(
        select(OrganizationInvite).where(
            OrganizationInvite.organization_id == organization_id,
            OrganizationInvite.email == normalized,
        )
    ).scalars().first()
    if existing is not None and existing.consumed_at is None and _not_expired(existing):
        raise ConflictError("An active invitation for this email already exists.")

    token, expires_at, jti = create_invite_token(
        email=normalized,
        organization_id=organization_id,
        role=role,
        ttl_minutes=settings.invite_ttl_minutes,
    )
    invite = OrganizationInvite(
        organization_id=organization_id,
        email=normalized,
        role=role,
        jti=jti,
        expires_at=expires_at,
        created_by_id=created_by.id,
    )
    db.add(invite)
    db.flush()
    return invite, token


def redeem_invite(db: Session, token: str, registration_email: str) -> OrganizationInvite:
    """Validate an invitation token for registration. Raises on any mismatch."""
    payload = decode_invite_token(token)
    invite = db.execute(
        select(OrganizationInvite).where(OrganizationInvite.jti == payload.jti)
    ).scalars().first()
    if invite is None:
        raise AuthenticationError("This invitation has been revoked.")
    if invite.consumed_at is not None:
        raise AuthenticationError("This invitation has already been used.")
    if _expired(invite):
        raise AuthenticationError("This invitation has expired.")
    if payload.sub.strip().lower() != registration_email.strip().lower():
        raise AuthenticationError("This invitation was issued for a different email address.")
    if payload.role != invite.role or payload.org_id != str(invite.organization_id):
        raise AuthenticationError("This invitation link is not valid.")
    return invite


def consume_invite(db: Session, invite: OrganizationInvite) -> None:
    invite.consumed_at = utcnow()
    db.flush()


def list_pending_invites(db: Session, organization_id: uuid.UUID) -> list[OrganizationInvite]:
    stmt = (
        select(OrganizationInvite)
        .where(OrganizationInvite.organization_id == organization_id)
        .where(OrganizationInvite.consumed_at.is_(None))
        .order_by(OrganizationInvite.created_at.desc())
    )
    return list(db.execute(stmt).scalars().all())


def revoke_invite(db: Session, organization_id: uuid.UUID, invite_id: uuid.UUID) -> None:
    """Delete the row: the persisted jti disappears, so the token can never
    be redeemed afterwards, even if a copy of it was already emailed."""
    invite = db.get(OrganizationInvite, invite_id)
    if invite is None or invite.organization_id != organization_id:
        raise NotFoundError("Invitation not found.")
    db.delete(invite)
    db.flush()


def _not_expired(invite: OrganizationInvite) -> bool:
    expires_at = ensure_utc(invite.expires_at)
    return expires_at is None or expires_at > utcnow()


def _expired(invite: OrganizationInvite) -> bool:
    return not _not_expired(invite)
