"""add category rules

Revision ID: 6bc7fd4dde6e
Revises: 992c0c3e5a5d
Create Date: 2026-12-21 12:08:45.362173

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6bc7fd4dde6e"
down_revision: str | None = "992c0c3e5a5d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "category_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("pattern", sa.String(length=100), nullable=False),
        sa.Column(
            "match_type",
            sa.Enum(
                "contains",
                "word",
                "starts_with",
                "exact",
                name="match_type",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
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
            ["category_id"],
            ["categories.id"],
            name=op.f("fk_category_rules_category_id_categories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_category_rules_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_category_rules")),
        sa.UniqueConstraint(
            "user_id", "pattern", "match_type", name="uq_category_rules_user_id_pattern"
        ),
    )
    op.create_index(
        op.f("ix_category_rules_category_id"), "category_rules", ["category_id"], unique=False
    )
    op.create_index(op.f("ix_category_rules_user_id"), "category_rules", ["user_id"], unique=False)
    op.add_column(
        "transactions",
        sa.Column(
            "categorized_by",
            sa.Enum(
                "manual",
                "rule",
                name="categorized_by",
                native_enum=False,
                create_constraint=True,
                length=10,
            ),
            nullable=True,
        ),
    )

    # Categorias que já existiam foram escolhidas pelo usuário.
    op.execute("UPDATE transactions SET categorized_by = 'manual' WHERE category_id IS NOT NULL")

    # Usuários existentes recebem as regras padrão, ligadas às categorias padrão pelo nome.
    from app.services.default_rules import DEFAULT_RULES

    for pattern, match_type, category_name in DEFAULT_RULES:
        op.execute(
            sa.text(
                "INSERT INTO category_rules (user_id, category_id, pattern, match_type, priority) "
                "SELECT c.user_id, c.id, :pattern, :match_type, 0 FROM categories c "
                "WHERE c.name = :category_name "
                "ON CONFLICT DO NOTHING"
            ).bindparams(pattern=pattern, match_type=match_type.value, category_name=category_name)
        )


def downgrade() -> None:
    op.drop_column("transactions", "categorized_by")
    op.drop_index(op.f("ix_category_rules_user_id"), table_name="category_rules")
    op.drop_index(op.f("ix_category_rules_category_id"), table_name="category_rules")
    op.drop_table("category_rules")
