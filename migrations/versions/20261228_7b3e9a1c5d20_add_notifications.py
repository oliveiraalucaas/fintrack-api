"""add notifications

Revision ID: 7b3e9a1c5d20
Revises: d2c9ed51b38e
Create Date: 2026-12-28 10:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '7b3e9a1c5d20'
down_revision: str | None = 'd2c9ed51b38e'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('notify_email', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('users', sa.Column('notify_days_ahead', sa.SmallInteger(), server_default='3', nullable=False))
    op.create_table('notification_logs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('ref_id', sa.Integer(), nullable=False),
    sa.Column('ref_key', sa.String(length=10), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_notification_logs_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notification_logs')),
    sa.UniqueConstraint('user_id', 'kind', 'ref_id', 'ref_key', name=op.f('uq_notification_logs_user_id'))
    )
    op.create_index(op.f('ix_notification_logs_user_id'), 'notification_logs', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_notification_logs_user_id'), table_name='notification_logs')
    op.drop_table('notification_logs')
    op.drop_column('users', 'notify_days_ahead')
    op.drop_column('users', 'notify_email')
