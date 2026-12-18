"""add created_at indexes declared by the timestamp mixin

Revision ID: c4d9e7a21f05
Revises: a3f8c1d92e47
Create Date: 2026-12-15

The timestamp mixin marks ``created_at`` as indexed, but the intelligence
hardening migration created ``github_install_states``, ``organization_invites``
and ``code_artifacts`` without those indexes. This migration closes the
autogenerate drift so ``alembic check`` reports no pending schema operations.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "c4d9e7a21f05"
down_revision: str | None = "a3f8c1d92e47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("github_install_states", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_github_install_states_created_at"), ["created_at"], unique=False)
    with op.batch_alter_table("organization_invites", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_organization_invites_created_at"), ["created_at"], unique=False)
    with op.batch_alter_table("code_artifacts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_code_artifacts_created_at"), ["created_at"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("code_artifacts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_code_artifacts_created_at"))
    with op.batch_alter_table("organization_invites", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_organization_invites_created_at"))
    with op.batch_alter_table("github_install_states", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_github_install_states_created_at"))
