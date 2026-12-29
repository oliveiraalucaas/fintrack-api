"""clear whatsapp numbers

Revision ID: e1f4a7b2c903
Revises: 9c4d2e7f1a30
Create Date: 2026-12-29 12:00:00

O WhatsApp está pausado (#57): apaga os números que chegaram a ser salvos
e desliga o aviso. As colunas ficam para uma possível retomada.
"""
from collections.abc import Sequence

from alembic import op


revision: str = 'e1f4a7b2c903'
down_revision: str | None = '9c4d2e7f1a30'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE users SET whatsapp_number = NULL, notify_whatsapp = false "
        "WHERE whatsapp_number IS NOT NULL OR notify_whatsapp"
    )


def downgrade() -> None:
    # os números apagados não voltam
    pass
