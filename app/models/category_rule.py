from sqlalchemy import Enum, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.models.enums import MatchType


class CategoryRule(TimestampMixin, Base):
    """Regra de categorização: se a descrição casar com `pattern`, usa `category_id`."""

    __tablename__ = "category_rules"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "pattern", "match_type", name="uq_category_rules_workspace_id_pattern"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), index=True
    )
    pattern: Mapped[str] = mapped_column(String(100))
    match_type: Mapped[MatchType] = mapped_column(
        Enum(
            MatchType,
            name="match_type",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda e: [m.value for m in e],
        ),
        default=MatchType.CONTAINS,
    )
    priority: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
