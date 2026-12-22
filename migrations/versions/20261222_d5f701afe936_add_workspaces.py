"""add workspaces

Cada usuário ganha um workspace pessoal (com o mesmo id, para o preenchimento ser direto)
e vira dono dele. Os dados passam a pertencer ao workspace; em transações, lançamentos
planejados e importações, o antigo user_id vira created_by_id (quem lançou).

Revision ID: d5f701afe936
Revises: fe1b8348daed
Create Date: 2026-12-22 18:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'd5f701afe936'
down_revision: str | None = 'fe1b8348daed'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# tabelas em que o dono deixa de ser o usuário e passa a ser só o workspace
WORKSPACE_ONLY = ('accounts', 'categories', 'category_rules', 'budgets')
# tabelas em que o user_id vira "quem lançou"
AUTHORED = ('transactions', 'planned_entries', 'statement_imports')
ALL_TABLES = (*WORKSPACE_ONLY, *AUTHORED, 'salary_settings')

# (tabela, nome antigo, colunas antigas, nome novo, colunas novas)
UNIQUES = (
    ('accounts', 'uq_accounts_user_id_name', ['user_id', 'name'],
     'uq_accounts_workspace_id_name', ['workspace_id', 'name']),
    ('categories', 'uq_categories_user_id_name', ['user_id', 'name'],
     'uq_categories_workspace_id_name', ['workspace_id', 'name']),
    ('category_rules', 'uq_category_rules_user_id_pattern', ['user_id', 'pattern', 'match_type'],
     'uq_category_rules_workspace_id_pattern', ['workspace_id', 'pattern', 'match_type']),
    ('budgets', 'uq_budgets_user_id_category_id', ['user_id', 'category_id'],
     'uq_budgets_workspace_id_category_id', ['workspace_id', 'category_id']),
    ('salary_settings', 'uq_salary_settings_user_month', ['user_id', 'effective_from'],
     'uq_salary_settings_member_month', ['workspace_id', 'user_id', 'effective_from']),
)
# (tabela, índice antigo por usuário, índice novo por workspace, segunda coluna)
COMPOSITE_INDEXES = (
    ('transactions', 'ix_transactions_user_id_date', 'ix_transactions_workspace_id_date', 'date'),
    ('planned_entries', 'ix_planned_entries_user_id_due_date',
     'ix_planned_entries_workspace_id_due_date', 'due_date'),
)


def upgrade() -> None:
    op.create_table('workspaces',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_workspaces'))
    )
    op.create_table('workspace_members',
    sa.Column('workspace_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('role', sa.Enum('owner', 'admin', 'editor', 'viewer', name='workspace_role', native_enum=False, create_constraint=True, length=10), nullable=False),
    sa.Column('is_default', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_workspace_members_user_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_workspace_members_workspace_id_workspaces'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('workspace_id', 'user_id', name=op.f('pk_workspace_members'))
    )
    op.create_index(op.f('ix_workspace_members_user_id'), 'workspace_members', ['user_id'], unique=False)
    op.create_index('uq_workspace_members_one_default', 'workspace_members', ['user_id'], unique=True, postgresql_where=sa.text('is_default'))
    op.create_index('uq_workspace_members_one_owner', 'workspace_members', ['workspace_id'], unique=True, postgresql_where=sa.text("role = 'owner'"))

    # Um workspace pessoal por usuário, com o mesmo id do usuário.
    op.execute("INSERT INTO workspaces (id, name) SELECT id, 'Pessoal' FROM users")
    op.execute(
        "SELECT setval(pg_get_serial_sequence('workspaces', 'id'), "
        "COALESCE((SELECT MAX(id) FROM workspaces), 0) + 1, false)"
    )
    op.execute(
        "INSERT INTO workspace_members (workspace_id, user_id, role, is_default) "
        "SELECT id, id, 'owner', true FROM users"
    )

    for table in ALL_TABLES:
        op.add_column(table, sa.Column('workspace_id', sa.Integer(), nullable=True))
        op.execute(f'UPDATE {table} SET workspace_id = user_id')  # noqa: S608 - nomes fixos
        op.alter_column(table, 'workspace_id', nullable=False)
        op.create_foreign_key(
            op.f(f'fk_{table}_workspace_id_workspaces'), table, 'workspaces',
            ['workspace_id'], ['id'], ondelete='CASCADE',
        )

    for table, old, _, new, columns in UNIQUES:
        op.drop_constraint(old, table, type_='unique')
        op.create_unique_constraint(new, table, columns)
    for table, old, new, column in COMPOSITE_INDEXES:
        op.drop_index(old, table_name=table)
        op.create_index(new, table, ['workspace_id', column], unique=False)

    for table in ('accounts', 'categories', 'category_rules', 'budgets', 'salary_settings',
                  'statement_imports'):
        op.create_index(op.f(f'ix_{table}_workspace_id'), table, ['workspace_id'], unique=False)

    for table in WORKSPACE_ONLY:
        op.drop_index(op.f(f'ix_{table}_user_id'), table_name=table)
        op.drop_constraint(op.f(f'fk_{table}_user_id_users'), table, type_='foreignkey')
        op.drop_column(table, 'user_id')

    op.drop_index(op.f('ix_statement_imports_user_id'), table_name='statement_imports')
    for table in AUTHORED:
        op.drop_constraint(op.f(f'fk_{table}_user_id_users'), table, type_='foreignkey')
        op.alter_column(table, 'user_id', new_column_name='created_by_id', nullable=True)
        op.create_foreign_key(
            op.f(f'fk_{table}_created_by_id_users'), table, 'users',
            ['created_by_id'], ['id'], ondelete='SET NULL',
        )
        op.create_index(op.f(f'ix_{table}_created_by_id'), table, ['created_by_id'], unique=False)


def downgrade() -> None:
    """Volta para "um usuário, um conjunto de dados": tudo de um workspace vai para o
    dono dele. Só faz sentido enquanto cada workspace tiver um único membro."""
    for table in AUTHORED:
        op.drop_index(op.f(f'ix_{table}_created_by_id'), table_name=table)
        op.drop_constraint(op.f(f'fk_{table}_created_by_id_users'), table, type_='foreignkey')
        op.alter_column(table, 'created_by_id', new_column_name='user_id')

    for table in (*WORKSPACE_ONLY, *AUTHORED):
        if table in WORKSPACE_ONLY:
            op.add_column(table, sa.Column('user_id', sa.Integer(), nullable=True))
        op.execute(
            f'UPDATE {table} t SET user_id = m.user_id FROM workspace_members m '  # noqa: S608
            "WHERE m.workspace_id = t.workspace_id AND m.role = 'owner'"
        )
        op.alter_column(table, 'user_id', nullable=False)
        op.create_foreign_key(
            op.f(f'fk_{table}_user_id_users'), table, 'users', ['user_id'], ['id'],
            ondelete='CASCADE',
        )
    for table in (*WORKSPACE_ONLY, 'statement_imports'):
        op.create_index(op.f(f'ix_{table}_user_id'), table, ['user_id'], unique=False)

    for table, old, new, column in COMPOSITE_INDEXES:
        op.drop_index(new, table_name=table)
        op.create_index(old, table, ['user_id', column], unique=False)
    for table, old, old_columns, new, _ in UNIQUES:
        op.drop_constraint(new, table, type_='unique')
        op.create_unique_constraint(old, table, old_columns)

    for table in ALL_TABLES:
        if table != 'transactions' and table != 'planned_entries':
            op.drop_index(op.f(f'ix_{table}_workspace_id'), table_name=table)
        op.drop_constraint(op.f(f'fk_{table}_workspace_id_workspaces'), table, type_='foreignkey')
        op.drop_column(table, 'workspace_id')

    op.drop_index('uq_workspace_members_one_owner', table_name='workspace_members')
    op.drop_index('uq_workspace_members_one_default', table_name='workspace_members')
    op.drop_index(op.f('ix_workspace_members_user_id'), table_name='workspace_members')
    op.drop_table('workspace_members')
    op.drop_table('workspaces')
