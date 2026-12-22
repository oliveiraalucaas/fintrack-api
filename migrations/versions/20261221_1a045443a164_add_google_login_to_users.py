"""add google login to users

Revision ID: 1a045443a164
Revises: 1bf7bdfa2668
Create Date: 2026-12-21 20:41:44.905194

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "1a045443a164"
down_revision: str | None = "1bf7bdfa2668"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    op.add_column(
        "users", sa.Column("tokens_valid_after", sa.DateTime(timezone=True), nullable=True)
    )
    op.alter_column(
        "users", "hashed_password", existing_type=sa.VARCHAR(length=255), nullable=True
    )
    op.create_unique_constraint(op.f("uq_users_google_sub"), "users", ["google_sub"])
    op.create_check_constraint(
        op.f("ck_users_login_method"),
        "users",
        "hashed_password IS NOT NULL OR google_sub IS NOT NULL",
    )


def downgrade() -> None:
    # Sem senha não há como voltar ao esquema antigo; recusa em vez de apagar contas.
    google_only = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM users WHERE hashed_password IS NULL"))
        .scalar_one()
    )
    if google_only:
        raise RuntimeError(
            f"{google_only} conta(s) só têm login com o Google; o downgrade apagaria o acesso"
        )
    op.drop_constraint(op.f("ck_users_login_method"), "users", type_="check")
    op.drop_constraint(op.f("uq_users_google_sub"), "users", type_="unique")
    op.alter_column(
        "users", "hashed_password", existing_type=sa.VARCHAR(length=255), nullable=False
    )
    op.drop_column("users", "tokens_valid_after")
    op.drop_column("users", "google_sub")
