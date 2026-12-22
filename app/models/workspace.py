from sqlalchemy import Boolean, Enum, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.models.enums import WorkspaceRole


class Workspace(TimestampMixin, Base):
    """Ambiente financeiro: as contas, categorias, transações e o planejamento ficam aqui.

    Todo usuário ganha um workspace pessoal no cadastro e pode criar outros (ex.: "Casa",
    dividido com o cônjuge). Quem acessa e com que poder fica em `WorkspaceMember`.
    """

    __tablename__ = "workspaces"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))


class WorkspaceMember(TimestampMixin, Base):
    __tablename__ = "workspace_members"
    __table_args__ = (
        # cada workspace tem exatamente um dono (a posse pode ser transferida)
        Index(
            "uq_workspace_members_one_owner",
            "workspace_id",
            unique=True,
            postgresql_where=text("role = 'owner'"),
        ),
        # o workspace aberto quando a requisição não diz qual (sem X-Workspace-Id)
        Index(
            "uq_workspace_members_one_default",
            "user_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[WorkspaceRole] = mapped_column(
        Enum(
            WorkspaceRole,
            name="workspace_role",
            native_enum=False,
            create_constraint=True,
            length=10,
            values_callable=lambda e: [m.value for m in e],
        )
    )
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
