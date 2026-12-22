from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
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


def _role_enum(name: str) -> Enum:
    return Enum(
        WorkspaceRole,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=10,
        values_callable=lambda e: [m.value for m in e],
    )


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
    role: Mapped[WorkspaceRole] = mapped_column(_role_enum("workspace_role"))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class WorkspaceInvite(TimestampMixin, Base):
    """Convite por link para entrar num workspace.

    O link leva um token aleatório; aqui fica só o hash (SHA-256), então quem lê o banco
    não consegue usar o convite. Só a pessoa com o e-mail convidado aceita, uma vez só:
    o convite é apagado ao ser aceito. Um convite novo para o mesmo e-mail substitui o
    anterior.
    """

    __tablename__ = "workspace_invites"
    __table_args__ = (
        UniqueConstraint("workspace_id", "email", name="uq_workspace_invites_workspace_email"),
        # a posse só muda por transferência, nunca por convite
        CheckConstraint("role <> 'owner'", name="role_not_owner"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # sem índice próprio: o único (workspace_id, email) já começa por esta coluna
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[WorkspaceRole] = mapped_column(_role_enum("invite_role"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
