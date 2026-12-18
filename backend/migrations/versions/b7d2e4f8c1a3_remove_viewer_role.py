"""remove retired viewer role

Revision ID: b7d2e4f8c1a3
Revises: f3a1c8d5e2b7
Create Date: 2026-12-17

The product exposes exactly two roles: administrator and developer (stored as
``engineer``). This migration retires the old read-only ``viewer`` role without
touching user rows:

* role assignments pointing at the ``viewer`` row are deleted from
  ``user_roles``;
* the ``viewer`` row itself is deleted from ``roles``.

No user account is deleted or promoted. Any account that only held the viewer
role is left without a role (no operational permissions) until an administrator
assigns one of the two supported roles. Historical rows that mention ``viewer``
as a plain string (past audit entries, consumed invitations) are left
untouched, and no table or column is dropped.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2e4f8c1a3"
down_revision: str | None = "f3a1c8d5e2b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_roles = sa.table(
    "roles",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("description", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)
_user_roles = sa.table(
    "user_roles",
    sa.column("user_id", sa.Uuid()),
    sa.column("role_id", sa.Uuid()),
)


def upgrade() -> None:
    bind = op.get_bind()
    viewer_ids = sa.select(_roles.c.id).where(_roles.c.name == "viewer")
    # Delete assignments first so foreign keys stay satisfied on every backend.
    bind.execute(sa.delete(_user_roles).where(_user_roles.c.role_id.in_(viewer_ids)))
    bind.execute(sa.delete(_roles).where(_roles.c.name == "viewer"))


def downgrade() -> None:
    bind = op.get_bind()
    existing = bind.execute(sa.select(_roles.c.id).where(_roles.c.name == "viewer")).first()
    if existing is not None:
        return
    now = datetime.now(UTC)
    bind.execute(
        sa.insert(_roles).values(
            id=uuid.uuid4(),
            name="viewer",
            description="Read-only access to dashboards, incidents, logs and reports.",
            created_at=now,
            updated_at=now,
        )
    )
