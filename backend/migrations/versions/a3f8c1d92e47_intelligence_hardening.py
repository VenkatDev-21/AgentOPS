"""intelligence hardening: install states, invites, artifacts, scanner metadata

Revision ID: a3f8c1d92e47
Revises: 8bdb180c0db9
Create Date: 2026-12-04

Adds the tables required by the production-readiness remediation:

* ``github_install_states`` — one-time-use nonces binding an installation
  callback to one organization and user (finding F2).
* ``organization_invites`` — single-use enrollment tokens for multi-organization
  onboarding (finding F3).
* ``code_artifacts`` — index over the on-disk artifact store (finding F5).
* ``scan_executions.scanner_version`` — real executions report the tool version;
  demo fixtures leave it NULL (directive §5).
* ``repositories.detected_manifests`` — manifest files observed by repository
  analysis (directive §5).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a3f8c1d92e47"
down_revision: str | None = "8bdb180c0db9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "github_install_states",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], name=op.f("fk_github_install_states_organization_id_organizations"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_github_install_states_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_github_install_states")),
    )
    with op.batch_alter_table("github_install_states", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_github_install_states_organization_id"), ["organization_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_github_install_states_user_id"), ["user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_github_install_states_jti"), ["jti"], unique=True)

    op.create_table(
        "organization_invites",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=40), nullable=False),
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], name=op.f("fk_organization_invites_organization_id_organizations"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"], name=op.f("fk_organization_invites_created_by_id_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_invites")),
    )
    with op.batch_alter_table("organization_invites", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_organization_invites_organization_id"), ["organization_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_organization_invites_email"), ["email"], unique=False)
        batch_op.create_index(batch_op.f("ix_organization_invites_jti"), ["jti"], unique=True)

    op.create_table(
        "code_artifacts",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=True),
        sa.Column("scan_job_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], name=op.f("fk_code_artifacts_organization_id_organizations"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"], ["repositories.id"], name=op.f("fk_code_artifacts_repository_id_repositories"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["scan_job_id"], ["scan_jobs.id"], name=op.f("fk_code_artifacts_scan_job_id_scan_jobs"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_artifacts")),
        sa.UniqueConstraint("organization_id", "path", name="uq_code_artifact_org_path"),
    )
    with op.batch_alter_table("code_artifacts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_code_artifacts_organization_id"), ["organization_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_code_artifacts_repository_id"), ["repository_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_code_artifacts_scan_job_id"), ["scan_job_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_code_artifacts_path"), ["path"], unique=False)

    with op.batch_alter_table("scan_executions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("scanner_version", sa.String(length=60), nullable=True))

    with op.batch_alter_table("repositories", schema=None) as batch_op:
        batch_op.add_column(sa.Column("detected_manifests", _json(), nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    with op.batch_alter_table("repositories", schema=None) as batch_op:
        batch_op.drop_column("detected_manifests")
    with op.batch_alter_table("scan_executions", schema=None) as batch_op:
        batch_op.drop_column("scanner_version")
    op.drop_table("code_artifacts")
    op.drop_table("organization_invites")
    op.drop_table("github_install_states")
