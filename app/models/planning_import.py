import datetime as dt
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.user import User


class PlanningImport(TimestampMixin, Base):
    """Uma importação da planilha no planejamento (histórico e desfazer).

    Não guarda o arquivo nem o nome dele: só quando foi, quem importou e o que criou.
    """

    __tablename__ = "planning_imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    # quem importou; fica vazio se a pessoa excluir a conta (a importação continua)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    entry_count: Mapped[int] = mapped_column(Integer)
    first_due_date: Mapped[dt.date | None] = mapped_column(Date)
    last_due_date: Mapped[dt.date | None] = mapped_column(Date)
    created_by: Mapped["User | None"] = relationship(lazy="selectin")

    @property
    def created_by_name(self) -> str | None:
        return self.created_by.full_name if self.created_by is not None else None
