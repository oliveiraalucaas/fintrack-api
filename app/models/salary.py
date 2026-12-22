import datetime as dt
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class SalarySetting(TimestampMixin, Base):
    """Salário fixo de um membro do workspace a partir de um mês.

    Vale para esse mês e os seguintes, até o próximo registro: um aumento em março não
    muda janeiro e fevereiro. Valor 0 encerra o salário. Num workspace de casal, cada
    pessoa tem o seu, e a renda do planejamento é a soma.
    """

    __tablename__ = "salary_settings"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "user_id", "effective_from", name="uq_salary_settings_member_month"
        ),
        CheckConstraint("amount >= 0", name="amount_not_negative"),
        CheckConstraint("pay_day BETWEEN 1 AND 31", name="pay_day_range"),
        CheckConstraint("EXTRACT(DAY FROM effective_from) = 1", name="effective_from_first_day"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    effective_from: Mapped[dt.date] = mapped_column(Date)  # sempre o dia 1 do mês
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    pay_day: Mapped[int] = mapped_column(default=5)
    description: Mapped[str] = mapped_column(String(80), default="Salário")
