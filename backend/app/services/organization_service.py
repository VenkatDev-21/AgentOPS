"""Organization and role bootstrapping plus self-serve provisioning.

A single default organization keeps the MVP simple while every table still
carries ``organization_id``, so enabling real multi-tenancy later is a matter of
issuing more organizations rather than reshaping the schema. Provisioning
(finding F3) is gated behind ``ORGANIZATION_PROVISIONING_ENABLED``.
"""

from __future__ import annotations

import re

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ServiceUnavailableError
from app.core.logging import get_logger
from app.core.security import hash_password, validate_password_strength
from app.db.models.enums import ActorType, RoleName
from app.db.models.identity import Organization, Role, User

logger = get_logger(__name__)

DEFAULT_ORGANIZATION_SLUG = "agentops"
DEFAULT_ORGANIZATION_NAME = "AgentOps Demo Organization"

ROLE_DESCRIPTIONS: dict[str, str] = {
    RoleName.ADMIN: "Full administration: user management, settings, approvals and execution.",
    RoleName.ENGINEER: "Investigate incidents, run agents, submit and approve remediation.",
    RoleName.VIEWER: "Read-only access to dashboards, incidents, logs and reports.",
}


def get_or_create_default_organization(db: Session) -> Organization:
    organization = db.execute(
        select(Organization).where(Organization.slug == DEFAULT_ORGANIZATION_SLUG)
    ).scalar_one_or_none()
    if organization is None:
        organization = Organization(
            name=DEFAULT_ORGANIZATION_NAME,
            slug=DEFAULT_ORGANIZATION_SLUG,
            plan="standard",
            is_active=True,
            settings={"demo": True},
        )
        db.add(organization)
        db.flush()
    return organization


def ensure_roles(db: Session) -> dict[str, Role]:
    existing = {
        role.name: role for role in db.execute(select(Role)).scalars().all()
    }
    roles: dict[str, Role] = {}
    for name, description in ROLE_DESCRIPTIONS.items():
        role = existing.get(name)
        if role is None:
            role = Role(name=name, description=description)
            db.add(role)
            db.flush()
        roles[name] = role
    return roles


def bootstrap_identity(db: Session) -> Organization:
    """Idempotent startup step: default org + the three system roles."""
    organization = get_or_create_default_organization(db)
    ensure_roles(db)
    return organization


def bootstrap_first_admin(db: Session) -> User | None:
    """Create the first administrator from configuration, exactly once.

    Managed platforms give no shell, so the documented development flow (seed
    demo accounts, rotate the password, switch to production) cannot be run
    there. This hook runs at startup and acts only when both
    ``BOOTSTRAP_ADMIN_EMAIL`` and ``BOOTSTRAP_ADMIN_PASSWORD`` are set *and* the
    users table is completely empty. It can therefore never mint a second
    account, reset a password or escalate an existing user. The password is
    checked against the same rules as the API and is never logged, audited or
    returned; operators remove both variables once the account exists.
    """
    email = (settings.bootstrap_admin_email or "").strip().lower()
    password = settings.bootstrap_admin_password or ""
    if not email or not password:
        return None

    if db.execute(select(User.id).limit(1)).first() is not None:
        # Normal steady state: the deployment already has accounts. Logged at
        # debug so a leftover variable does not noise up every restart.
        logger.debug(
            "bootstrap_admin_skipped",
            extra={"ctx": {"reason": "users_exist"}},
        )
        return None

    problems = validate_password_strength(password)
    if problems:
        # Refuse to boot rather than start a deployment nobody can administer.
        # The message names the rule, never the supplied value.
        raise RuntimeError(
            "BOOTSTRAP_ADMIN_PASSWORD does not meet the password policy: " + " ".join(problems)
        )

    from app.services.audit_service import record_audit  # local import avoids a cycle

    organization = get_or_create_default_organization(db)
    roles = ensure_roles(db)
    admin = User(
        organization_id=organization.id,
        email=email,
        full_name="Bootstrap Administrator",
        password_hash=hash_password(password),
        is_active=True,
        roles=[roles[RoleName.ADMIN]],
    )
    db.add(admin)
    db.flush()

    record_audit(
        db,
        action="auth.admin_bootstrapped",
        organization_id=organization.id,
        entity_type="user",
        entity_id=admin.id,
        description="First administrator created from bootstrap configuration",
        actor_type=ActorType.SYSTEM,
        actor_label="system",
        data={"email": email},
    )
    db.commit()
    logger.info(
        "bootstrap_admin_created",
        extra={"ctx": {"organization": organization.slug}},
    )
    return admin


# ------------------------------------------------------------------ provisioning
def get_organization_by_slug(db: Session, slug: str) -> Organization | None:
    return db.execute(
        select(Organization).where(Organization.slug == slug.strip().lower())
    ).scalar_one_or_none()


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug[:40] or "organization"


def _unique_slug(db: Session, name: str) -> str:
    base = _slugify(name)
    candidate = base
    suffix = 1
    while get_organization_by_slug(db, candidate) is not None:
        suffix += 1
        candidate = f"{base}-{suffix}"[:60]
    return candidate


def provision_organization(
    db: Session,
    *,
    actor: User,
    name: str,
    password: str,
    request: Request | None = None,
) -> tuple[Organization, User]:
    """Create a new organization and the actor's administrator account in it.

    Accounts are per organization (unique per org+email), so the actor's new
    account needs its own password; it is supplied here and never stored in
    logs or audit data. Disabled deployments refuse with 503.
    """
    if not settings.organization_provisioning_enabled:
        raise ServiceUnavailableError(
            "Organization provisioning is disabled on this deployment. "
            "An administrator must create organizations manually."
        )
    from app.services.audit_service import record_audit  # local import avoids a cycle

    organization = Organization(
        name=name.strip(),
        slug=_unique_slug(db, name),
        plan="standard",
        is_active=True,
        settings={},
    )
    db.add(organization)
    db.flush()

    roles = ensure_roles(db)
    admin = User(
        organization_id=organization.id,
        email=actor.email,
        full_name=actor.full_name,
        password_hash=hash_password(password),
        is_active=True,
        roles=[roles[RoleName.ADMIN]],
    )
    db.add(admin)
    db.flush()

    record_audit(
        db,
        action="org.provisioned",
        entity_type="organization",
        entity_id=organization.id,
        description=f"Organization '{organization.name}' provisioned",
        actor=actor,
        request=request,
        data={"slug": organization.slug},
    )
    db.commit()
    return organization, admin
