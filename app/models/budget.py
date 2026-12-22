from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class Budget(TimestampMixin, Base):
    """Meta mensal de gasto para uma categoria de despesa (vale para todos os meses)."""

    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint("workspace_id", "category_id", name="uq_budgets_workspace_id_category_id"),
        CheckConstraint("monthly_limit > 0", name="monthly_limit_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    monthly_limit: Mapped[Decimal] = mapped_column(Numeric(14, 2))
