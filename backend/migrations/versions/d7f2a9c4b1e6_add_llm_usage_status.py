"""persist llm usage accounting status

Revision ID: d7f2a9c4b1e6
Revises: c4d9e7a21f05
Create Date: 2026-12-15

Adds ``llm_usage_records.usage_status`` so ``usage_unknown`` (no provider usage
metadata) is distinct from provider-confirmed ``zero_usage``. The column is
nullable and additive: existing records are preserved and readers fall back
conservatively for rows without a stored status.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7f2a9c4b1e6"
down_revision: str | None = "c4d9e7a21f05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("llm_usage_records", schema=None) as batch_op:
        batch_op.add_column(sa.Column("usage_status", sa.String(length=24), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("llm_usage_records", schema=None) as batch_op:
        batch_op.drop_column("usage_status")
