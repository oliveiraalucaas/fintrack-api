"""link transactions to planned entries

Revision ID: b8d3f1e6a472
Revises: e1f4a7b2c903
Create Date: 2026-12-30 12:00:00

O resumo do mês passa a somar o extrato. Uma transação ligada a um lançamento
(a conta que ela pagou) não soma de novo.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'b8d3f1e6a472'
down_revision: str | None = 'e1f4a7b2c903'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('transactions', sa.Column('planned_entry_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f('fk_transactions_planned_entry_id_planned_entries'),
        'transactions',
        'planned_entries',
        ['planned_entry_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index(
        'uq_transactions_planned_entry_id',
        'transactions',
        ['planned_entry_id'],
        unique=True,
        postgresql_where=sa.text('planned_entry_id IS NOT NULL'),
    )


def downgrade() -> None:
    op.drop_index('uq_transactions_planned_entry_id', table_name='transactions')
    op.drop_constraint(
        op.f('fk_transactions_planned_entry_id_planned_entries'), 'transactions', type_='foreignkey'
    )
    op.drop_column('transactions', 'planned_entry_id')
