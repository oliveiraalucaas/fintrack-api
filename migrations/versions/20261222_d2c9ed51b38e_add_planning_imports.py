"""add planning imports

Revision ID: d2c9ed51b38e
Revises: c4d92b457f09
Create Date: 2026-12-22 22:33:08.071410

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'd2c9ed51b38e'
down_revision: str | None = 'c4d92b457f09'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('planning_imports',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('entry_count', sa.Integer(), nullable=False),
    sa.Column('first_due_date', sa.Date(), nullable=True),
    sa.Column('last_due_date', sa.Date(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name=op.f('fk_planning_imports_created_by_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_planning_imports_workspace_id_workspaces'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_planning_imports'))
    )
    op.create_index(op.f('ix_planning_imports_created_by_id'), 'planning_imports', ['created_by_id'], unique=False)
    op.create_index(op.f('ix_planning_imports_workspace_id'), 'planning_imports', ['workspace_id'], unique=False)
    op.add_column('planned_entries', sa.Column('import_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_planned_entries_import_id'), 'planned_entries', ['import_id'], unique=False)
    op.create_foreign_key(op.f('fk_planned_entries_import_id_planning_imports'), 'planned_entries', 'planning_imports', ['import_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint(op.f('fk_planned_entries_import_id_planning_imports'), 'planned_entries', type_='foreignkey')
    op.drop_index(op.f('ix_planned_entries_import_id'), table_name='planned_entries')
    op.drop_column('planned_entries', 'import_id')
    op.drop_index(op.f('ix_planning_imports_workspace_id'), table_name='planning_imports')
    op.drop_index(op.f('ix_planning_imports_created_by_id'), table_name='planning_imports')
    op.drop_table('planning_imports')
