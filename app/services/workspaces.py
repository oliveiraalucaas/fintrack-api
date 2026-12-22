"""Workspaces: quem acessa cada ambiente financeiro e com que papel."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import WorkspaceRole
from app.models.workspace import Workspace, WorkspaceMember
from app.schemas.workspace import WorkspaceRead
from app.services.categories import add_default_categories
from app.services.categorization import add_default_rules

PERSONAL_NAME = "Pessoal"

# Quanto maior, mais pode: um papel inclui tudo o que os de baixo podem.
ROLE_RANK = {
    WorkspaceRole.VIEWER: 0,
    WorkspaceRole.EDITOR: 1,
    WorkspaceRole.ADMIN: 2,
    WorkspaceRole.OWNER: 3,
}


def can(role: WorkspaceRole, needed: WorkspaceRole) -> bool:
    return ROLE_RANK[role] >= ROLE_RANK[needed]


@dataclass(frozen=True)
class Membership:
    workspace: Workspace
    member: WorkspaceMember

    @property
    def role(self) -> WorkspaceRole:
        return self.member.role

    def to_read(self) -> WorkspaceRead:
        return WorkspaceRead(
            id=self.workspace.id,
            name=self.workspace.name,
            role=self.member.role,
            is_default=self.member.is_default,
            created_at=self.workspace.created_at,
        )


def add_workspace(db: Session, owner_id: int, name: str, *, default: bool = False) -> Workspace:
    """Cria o workspace com `owner_id` como dono e as categorias e regras padrão
    (sem dar commit)."""
    workspace = Workspace(name=name)
    db.add(workspace)
    db.flush()
    db.add(
        WorkspaceMember(
            workspace_id=workspace.id,
            user_id=owner_id,
            role=WorkspaceRole.OWNER,
            is_default=default,
        )
    )
    add_default_categories(db, workspace.id)
    db.flush()
    add_default_rules(db, workspace.id)
    return workspace


def create_workspace(db: Session, owner_id: int, name: str) -> Membership:
    workspace = add_workspace(db, owner_id, name)
    db.commit()
    member = db.get_one(WorkspaceMember, (workspace.id, owner_id))
    return Membership(workspace, member)


def get_membership(db: Session, user_id: int, workspace_id: int | None) -> Membership | None:
    """O workspace pedido, se a pessoa for membro; sem id, o workspace padrão dela."""
    query = (
        select(Workspace, WorkspaceMember)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id)
    )
    if workspace_id is None:
        query = query.where(WorkspaceMember.is_default.is_(True))
    else:
        query = query.where(Workspace.id == workspace_id)
    row = db.execute(query).first()
    return Membership(row[0], row[1]) if row is not None else None


def default_workspace_id(db: Session, user_id: int) -> int:
    membership = get_membership(db, user_id, None)
    if membership is None:
        raise LookupError(f"usuário {user_id} sem workspace padrão")
    return membership.workspace.id


def list_memberships(db: Session, user_id: int) -> list[Membership]:
    rows = db.execute(
        select(Workspace, WorkspaceMember)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id)
        .order_by(WorkspaceMember.is_default.desc(), Workspace.name, Workspace.id)
    ).all()
    return [Membership(workspace, member) for workspace, member in rows]


def rename_workspace(db: Session, membership: Membership, name: str) -> Membership:
    membership.workspace.name = name
    db.commit()
    db.refresh(membership.workspace)
    return membership
