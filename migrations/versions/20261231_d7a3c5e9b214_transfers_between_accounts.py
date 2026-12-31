"""transfers between accounts

Revision ID: d7a3c5e9b214
Revises: c4e9a2d7f158
Create Date: 2026-12-31 10:00:00

Dinheiro entre as contas da pessoa (a fatura do cartão paga pela conta corrente): muda o
saldo das contas, mas não é receita nem despesa.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'd7a3c5e9b214'
down_revision: str | None = 'c4e9a2d7f158'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'transactions',
        sa.Column('is_transfer', sa.Boolean(), server_default='false', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('transactions', 'is_transfer')
