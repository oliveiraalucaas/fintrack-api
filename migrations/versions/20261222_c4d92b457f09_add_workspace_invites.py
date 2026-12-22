"""add workspace invites

Revision ID: c4d92b457f09
Revises: d5f701afe936
Create Date: 2026-12-22 14:20:40.189022

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'c4d92b457f09'
down_revision: str | None = 'd5f701afe936'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('workspace_invites',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('role', sa.Enum('owner', 'admin', 'editor', 'viewer', name='invite_role', native_enum=False, create_constraint=True, length=10), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('invited_by_id', sa.Integer(), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("role <> 'owner'", name=op.f('ck_workspace_invites_role_not_owner')),
    sa.ForeignKeyConstraint(['invited_by_id'], ['users.id'], name=op.f('fk_workspace_invites_invited_by_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_workspace_invites_workspace_id_workspaces'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_workspace_invites')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_workspace_invites_token_hash')),
    sa.UniqueConstraint('workspace_id', 'email', name='uq_workspace_invites_workspace_email')
    )
    op.create_index(op.f('ix_workspace_invites_invited_by_id'), 'workspace_invites', ['invited_by_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_workspace_invites_invited_by_id'), table_name='workspace_invites')
    op.drop_table('workspace_invites')
