"""add salary settings

Revision ID: fe1b8348daed
Revises: 3ab772a99ccc
Create Date: 2026-12-22 10:29:43.097682

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'fe1b8348daed'
down_revision: str | None = '3ab772a99ccc'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('salary_settings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('effective_from', sa.Date(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('pay_day', sa.Integer(), nullable=False),
    sa.Column('description', sa.String(length=80), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('EXTRACT(DAY FROM effective_from) = 1', name=op.f('ck_salary_settings_effective_from_first_day')),
    sa.CheckConstraint('amount >= 0', name=op.f('ck_salary_settings_amount_not_negative')),
    sa.CheckConstraint('pay_day BETWEEN 1 AND 31', name=op.f('ck_salary_settings_pay_day_range')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_salary_settings_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_salary_settings')),
    sa.UniqueConstraint('user_id', 'effective_from', name='uq_salary_settings_user_month')
    )
    op.create_index(op.f('ix_salary_settings_user_id'), 'salary_settings', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_salary_settings_user_id'), table_name='salary_settings')
    op.drop_table('salary_settings')
