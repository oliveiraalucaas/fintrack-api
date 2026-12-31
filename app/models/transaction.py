import datetime as dt
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import CategorizedBy

if TYPE_CHECKING:
    from app.models.user import User


class Transaction(TimestampMixin, Base):
    """Movimentação financeira. `amount` negativo é despesa e positivo é receita."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount <> 0", name="amount_not_zero"),
        Index("ix_transactions_workspace_id_date", "workspace_id", "date"),
        # Deduplicação da importação: a mesma linha de extrato não entra duas vezes na conta.
        # um lançamento do mês é pago por uma transação só (senão contaria duas vezes)
        Index(
            "uq_transactions_planned_entry_id",
            "planned_entry_id",
            unique=True,
            postgresql_where=text("planned_entry_id IS NOT NULL"),
        ),
        Index(
            "uq_transactions_account_id_fingerprint",
            "account_id",
            "fingerprint",
            unique=True,
            postgresql_where=text("fingerprint IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    # quem lançou; fica vazio se a pessoa excluir a conta (o lançamento continua)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="RESTRICT"), index=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    date: Mapped[dt.date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(String(255))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    import_id: Mapped[int | None] = mapped_column(
        ForeignKey("statement_imports.id", ondelete="SET NULL"), index=True
    )
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    # Lançamento do mês que esta transação pagou. Ligada, ela não soma de novo no mês;
    # solta, entra no resumo do mês como gasto ou receita avulsa.
    planned_entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("planned_entries.id", ondelete="SET NULL")
    )
    # dinheiro passando entre as contas da pessoa (ex.: a fatura do cartão paga pela conta
    # corrente): muda o saldo de cada conta, mas não é receita nem despesa
    is_transfer: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    categorized_by: Mapped[CategorizedBy | None] = mapped_column(
        Enum(
            CategorizedBy,
            name="categorized_by",
            native_enum=False,
            create_constraint=True,
            length=10,
            values_callable=lambda e: [m.value for m in e],
        )
    )
    created_by: Mapped["User | None"] = relationship(lazy="selectin")

    @property
    def created_by_name(self) -> str | None:
        return self.created_by.full_name if self.created_by is not None else None
