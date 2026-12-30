"""dashboard layout per user

Revision ID: c4e9a2d7f158
Revises: b8d3f1e6a472
Create Date: 2026-12-30 18:00:00

Quadros e números do Painel que cada pessoa escolheu. Vazio: o padrão.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'c4e9a2d7f158'
down_revision: str | None = 'b8d3f1e6a472'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('dashboard_layout', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'dashboard_layout')
