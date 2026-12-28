"""add whatsapp notifications

Revision ID: 9c4d2e7f1a30
Revises: 7b3e9a1c5d20
Create Date: 2026-12-28 18:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '9c4d2e7f1a30'
down_revision: str | None = '7b3e9a1c5d20'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('notify_whatsapp', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('users', sa.Column('whatsapp_number', sa.String(length=15), nullable=True))
    # os avisos já registrados foram todos por e-mail
    op.add_column('notification_logs', sa.Column('channel', sa.String(length=10), server_default='email', nullable=False))
    op.drop_constraint(op.f('uq_notification_logs_user_id'), 'notification_logs', type_='unique')
    op.create_unique_constraint(op.f('uq_notification_logs_user_id'), 'notification_logs', ['user_id', 'channel', 'kind', 'ref_id', 'ref_key'])


def downgrade() -> None:
    op.drop_constraint(op.f('uq_notification_logs_user_id'), 'notification_logs', type_='unique')
    op.execute("DELETE FROM notification_logs WHERE channel <> 'email'")
    op.create_unique_constraint(op.f('uq_notification_logs_user_id'), 'notification_logs', ['user_id', 'kind', 'ref_id', 'ref_key'])
    op.drop_column('notification_logs', 'channel')
    op.drop_column('users', 'whatsapp_number')
    op.drop_column('users', 'notify_whatsapp')
