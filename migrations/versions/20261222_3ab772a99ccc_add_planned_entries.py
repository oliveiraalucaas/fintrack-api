"""add planned entries

Revision ID: 3ab772a99ccc
Revises: 1a045443a164
Create Date: 2026-12-22 09:46:36.101698

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '3ab772a99ccc'
down_revision: str | None = '1a045443a164'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('planned_entries',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.Enum('expense', 'income', 'receivable', name='planned_kind', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('status', sa.Enum('pending', 'paid', name='planned_status', native_enum=False, create_constraint=True, length=10), nullable=False),
    sa.Column('due_date', sa.Date(), nullable=False),
    sa.Column('expected_date', sa.Date(), nullable=True),
    sa.Column('description', sa.String(length=255), nullable=False),
    sa.Column('person', sa.String(length=80), nullable=True),
    sa.Column('category_id', sa.Integer(), nullable=True),
    sa.Column('expected_amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('actual_amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('series_id', sa.String(length=36), nullable=True),
    sa.Column('installment_number', sa.Integer(), nullable=False),
    sa.Column('installment_total', sa.Integer(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind <> 'receivable' OR person IS NOT NULL", name=op.f('ck_planned_entries_receivable_person')),
    sa.CheckConstraint('actual_amount IS NULL OR actual_amount > 0', name=op.f('ck_planned_entries_actual_amount_positive')),
    sa.CheckConstraint('expected_amount > 0', name=op.f('ck_planned_entries_expected_amount_positive')),
    sa.CheckConstraint('installment_number >= 1 AND installment_number <= installment_total AND installment_total <= 120', name=op.f('ck_planned_entries_installment_range')),
    sa.ForeignKeyConstraint(['category_id'], ['categories.id'], name=op.f('fk_planned_entries_category_id_categories'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_planned_entries_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_planned_entries'))
    )
    op.create_index(op.f('ix_planned_entries_category_id'), 'planned_entries', ['category_id'], unique=False)
    op.create_index(op.f('ix_planned_entries_series_id'), 'planned_entries', ['series_id'], unique=False)
    op.create_index('ix_planned_entries_user_id_due_date', 'planned_entries', ['user_id', 'due_date'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_planned_entries_user_id_due_date', table_name='planned_entries')
    op.drop_index(op.f('ix_planned_entries_series_id'), table_name='planned_entries')
    op.drop_index(op.f('ix_planned_entries_category_id'), table_name='planned_entries')
    op.drop_table('planned_entries')
