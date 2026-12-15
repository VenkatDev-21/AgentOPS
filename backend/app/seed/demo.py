"""Deterministic demo data for the AgentOps demo environment.

Everything created here is labelled ``is_sample=True`` in the database and shown
as "sample data" in the UI. These credentials are for local demonstration only
and are refused when ``APP_ENV=production``.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.db.models import Base
from app.db.models.enums import RoleName
from app.db.models.identity import User
from app.db.session import engine, init_db, session_scope
from app.services.organization_service import ensure_roles, get_or_create_default_organization


@dataclass(frozen=True)
class DemoUser:
    email: str
    full_name: str
    role: str
    password: str


DEMO_USERS: tuple[DemoUser, ...] = (
    DemoUser("admin@agentops.dev", "Aarav Mehta", RoleName.ADMIN, "Admin@12345"),
    DemoUser("engineer@agentops.dev", "Priya Sharma", RoleName.ENGINEER, "Engineer@12345"),
    DemoUser("viewer@agentops.dev", "Rahul Verma", RoleName.VIEWER, "Viewer@12345"),
)


def seed_identity(db: Session) -> dict[str, User]:
    """Create the demo accounts for the default organization (idempotent)."""
    if settings.is_production:
        raise RuntimeError("Demo data seeding is disabled in production.")

    organization = get_or_create_default_organization(db)
    roles = ensure_roles(db)
    created: dict[str, User] = {}

    for demo in DEMO_USERS:
        existing = db.execute(
            select(User).where(
                User.organization_id == organization.id, User.email == demo.email
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = User(
                organization_id=organization.id,
                email=demo.email,
                full_name=demo.full_name,
                password_hash=hash_password(demo.password),
                is_active=True,
                roles=[roles[demo.role]],
            )
            db.add(existing)
            db.flush()
        created[demo.role] = existing

    db.commit()
    return created


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed AgentOps demo data")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop and recreate all tables before seeding (destroys local data).",
    )
    args = parser.parse_args()
    if args.reset:
        # Only reached when the operator passes --reset explicitly.
        print("Dropping all tables before seeding (--reset).")
        Base.metadata.drop_all(bind=engine)

    init_db()
    with session_scope() as db:
        users = seed_identity(db)

    print("Demo accounts ready (sample data):")
    for demo in DEMO_USERS:
        print(f"  {demo.role:<9} {demo.email:<24} password: {demo.password}")
    print(f"  users in organization: {len(users)}")


if __name__ == "__main__":
    main()
