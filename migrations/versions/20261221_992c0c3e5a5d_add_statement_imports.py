"""add statement imports

Revision ID: 992c0c3e5a5d
Revises: 871f938de6c0
Create Date: 2026-12-21 11:59:36.438061

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "992c0c3e5a5d"
down_revision: str | None = "871f938de6c0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "statement_imports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("format", sa.String(length=30), nullable=False),
        sa.Column("total_rows", sa.Integer(), nullable=False),
        sa.Column("imported_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("error_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_statement_imports_account_id_accounts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_statement_imports_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_statement_imports")),
    )
    op.create_index(
        op.f("ix_statement_imports_user_id"), "statement_imports", ["user_id"], unique=False
    )
    op.add_column("transactions", sa.Column("import_id", sa.Integer(), nullable=True))
    op.add_column("transactions", sa.Column("fingerprint", sa.String(length=64), nullable=True))
    op.create_index(op.f("ix_transactions_import_id"), "transactions", ["import_id"], unique=False)
    op.create_index(
        "uq_transactions_account_id_fingerprint",
        "transactions",
        ["account_id", "fingerprint"],
        unique=True,
        postgresql_where=sa.text("fingerprint IS NOT NULL"),
    )
    op.create_foreign_key(
        op.f("fk_transactions_import_id_statement_imports"),
        "transactions",
        "statement_imports",
        ["import_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_transactions_import_id_statement_imports"), "transactions", type_="foreignkey"
    )
    op.drop_index(
        "uq_transactions_account_id_fingerprint",
        table_name="transactions",
        postgresql_where=sa.text("fingerprint IS NOT NULL"),
    )
    op.drop_index(op.f("ix_transactions_import_id"), table_name="transactions")
    op.drop_column("transactions", "fingerprint")
    op.drop_column("transactions", "import_id")
    op.drop_index(op.f("ix_statement_imports_user_id"), table_name="statement_imports")
    op.drop_table("statement_imports")
