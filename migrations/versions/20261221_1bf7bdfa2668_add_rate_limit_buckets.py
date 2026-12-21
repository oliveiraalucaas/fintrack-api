"""add rate limit buckets

Revision ID: 1bf7bdfa2668
Revises: 39d3399f76c4
Create Date: 2026-12-21 13:31:29.186325

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "1bf7bdfa2668"
down_revision: str | None = "39d3399f76c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_buckets",
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_rate_limit_buckets")),
    )
    op.create_index(
        op.f("ix_rate_limit_buckets_window_start"),
        "rate_limit_buckets",
        ["window_start"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_rate_limit_buckets_window_start"), table_name="rate_limit_buckets")
    op.drop_table("rate_limit_buckets")
