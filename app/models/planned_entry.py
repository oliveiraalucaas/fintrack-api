import datetime as dt
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, Enum, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import PlannedKind, PlannedStatus

if TYPE_CHECKING:
    from app.models.user import User

MAX_INSTALLMENTS = 120  # 10 anos de parcelas mensais


def _enum(enum: type[PlannedKind] | type[PlannedStatus], name: str) -> Enum:
    return Enum(
        enum,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=10,
        values_callable=lambda e: [m.value for m in e],
    )


class PlannedEntry(TimestampMixin, Base):
    """Lançamento planejado do mês: conta a pagar, entrada prevista ou valor a receber.

    Diferente de `Transaction` (o que de fato passou pela conta, vindo do extrato), aqui
    fica o planejamento: valor previsto, valor real quando houver, status e parcelas.
    Uma compra parcelada vira uma linha por parcela, todas com o mesmo `series_id`.
    """

    __tablename__ = "planned_entries"
    __table_args__ = (
        CheckConstraint("expected_amount > 0", name="expected_amount_positive"),
        CheckConstraint(
            "actual_amount IS NULL OR actual_amount > 0", name="actual_amount_positive"
        ),
        CheckConstraint(
            f"installment_number >= 1 AND installment_number <= installment_total "
            f"AND installment_total <= {MAX_INSTALLMENTS}",
            name="installment_range",
        ),
        CheckConstraint("kind <> 'receivable' OR person IS NOT NULL", name="receivable_person"),
        Index("ix_planned_entries_workspace_id_due_date", "workspace_id", "due_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    # quem lançou; fica vazio se a pessoa excluir a conta (o lançamento continua)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[PlannedKind] = mapped_column(_enum(PlannedKind, "planned_kind"))
    status: Mapped[PlannedStatus] = mapped_column(
        _enum(PlannedStatus, "planned_status"), default=PlannedStatus.PENDING
    )
    due_date: Mapped[dt.date] = mapped_column(Date)
    expected_date: Mapped[dt.date | None] = mapped_column(Date)  # quando a pessoa disse que paga
    description: Mapped[str] = mapped_column(String(255))
    person: Mapped[str | None] = mapped_column(String(80))
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    actual_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    series_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # importação da planilha que criou o lançamento (vazio nos lançados à mão); desfazer a
    # importação apaga os lançamentos dela
    import_id: Mapped[int | None] = mapped_column(
        ForeignKey("planning_imports.id", ondelete="SET NULL"), index=True
    )
    installment_number: Mapped[int] = mapped_column(default=1)
    installment_total: Mapped[int] = mapped_column(default=1)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped["User | None"] = relationship(lazy="selectin")

    @property
    def created_by_name(self) -> str | None:
        return self.created_by.full_name if self.created_by is not None else None
