"""add website scanning and investigation enrichment fields

Revision ID: f3a1c8d5e2b7
Revises: d7f2a9c4b1e6
Create Date: 2026-12-16

Additive, nullable/defaulted columns only:

* ``repositories.website_url``, ``repositories.website_authorized`` and
  ``repositories.last_website_scan_at`` let a repository carry an explicitly
  authorized website target for bounded health audits.
* ``code_investigations`` gains the structured assessment fields required by
  the investigation view: affected component, business impact, recommended
  remediation, validation steps, auto-remediation safety flag and the
  manual-investigation flag.

Existing rows are preserved: every new column is either nullable or has a
server default, and no existing column is modified or dropped.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a1c8d5e2b7"
down_revision: str | None = "d7f2a9c4b1e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("repositories", schema=None) as batch_op:
        batch_op.add_column(sa.Column("website_url", sa.String(length=2048), nullable=True))
        batch_op.add_column(
            sa.Column(
                "website_authorized",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("last_website_scan_at", sa.DateTime(timezone=True), nullable=True)
        )

    with op.batch_alter_table("code_investigations", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "affected_component",
                sa.Text(),
                nullable=False,
                server_default="",
            )
        )
        batch_op.add_column(
            sa.Column(
                "business_impact",
                sa.Text(),
                nullable=False,
                server_default="",
            )
        )
        batch_op.add_column(
            sa.Column(
                "recommended_remediation",
                sa.Text(),
                nullable=False,
                server_default="",
            )
        )
        batch_op.add_column(sa.Column("validation_steps", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "auto_remediation_safe",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column(
                "requires_manual_investigation",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("code_investigations", schema=None) as batch_op:
        batch_op.drop_column("requires_manual_investigation")
        batch_op.drop_column("auto_remediation_safe")
        batch_op.drop_column("validation_steps")
        batch_op.drop_column("recommended_remediation")
        batch_op.drop_column("business_impact")
        batch_op.drop_column("affected_component")

    with op.batch_alter_table("repositories", schema=None) as batch_op:
        batch_op.drop_column("last_website_scan_at")
        batch_op.drop_column("website_authorized")
        batch_op.drop_column("website_url")
