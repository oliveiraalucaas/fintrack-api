"""Workspaces: quem acessa cada ambiente financeiro e com que papel."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models.enums import WorkspaceRole
from app.models.salary import SalarySetting
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceInvite, WorkspaceMember
from app.schemas.workspace import (
    InviteCreate,
    InviteCreated,
    InvitePreview,
    InviteRead,
    MemberRead,
    PendingInvite,
    WorkspaceRead,
)
from app.services.categories import add_default_categories
from app.services.categorization import add_default_rules
from app.services.errors import ConflictError, ForbiddenError, NotFoundError

PERSONAL_NAME = "Pessoal"
INVITE_TTL = timedelta(days=7)
MAX_PENDING_INVITES = 20

# Quanto maior, mais pode: um papel inclui tudo o que os de baixo podem.
ROLE_RANK = {
    WorkspaceRole.VIEWER: 0,
    WorkspaceRole.EDITOR: 1,
    WorkspaceRole.ADMIN: 2,
    WorkspaceRole.OWNER: 3,
}


def can(role: WorkspaceRole, needed: WorkspaceRole) -> bool:
    return ROLE_RANK[role] >= ROLE_RANK[needed]


def outranks(role: WorkspaceRole, other: WorkspaceRole) -> bool:
    """`role` está acima de `other`: só assim dá para convidar, promover ou remover."""
    return ROLE_RANK[role] > ROLE_RANK[other]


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
    """Cria um workspace novo. Vira o padrão só se a pessoa estiver sem nenhum."""
    has_default = get_membership(db, owner_id, None) is not None
    workspace = add_workspace(db, owner_id, name, default=not has_default)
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


def set_default(db: Session, membership: Membership) -> Membership:
    """Torna este o workspace aberto quando a requisição não manda X-Workspace-Id."""
    user_id = membership.member.user_id
    db.execute(
        update(WorkspaceMember)
        .where(WorkspaceMember.user_id == user_id, WorkspaceMember.is_default.is_(True))
        .values(is_default=False)
    )
    db.flush()  # o índice único parcial só aceita um padrão por pessoa
    membership.member.is_default = True
    db.commit()
    db.refresh(membership.member)
    return membership


def ensure_default(db: Session, user_id: int) -> None:
    """Depois de sair de um workspace (ou de ele ser excluído), escolhe outro padrão:
    o mais antigo de que a pessoa é dona ou, se não houver, o mais antigo em que ela
    participa. Quem fica sem nenhum ganha um "Pessoal" novo, vazio: toda conta sempre
    tem um workspace."""
    if get_membership(db, user_id, None) is not None:
        return
    candidate = db.scalars(
        select(WorkspaceMember)
        .where(WorkspaceMember.user_id == user_id)
        .order_by(
            (WorkspaceMember.role == WorkspaceRole.OWNER).desc(),
            WorkspaceMember.created_at,
            WorkspaceMember.workspace_id,
        )
        .limit(1)
    ).first()
    if candidate is None:
        add_workspace(db, user_id, PERSONAL_NAME, default=True)
    else:
        candidate.is_default = True
    db.flush()


def delete_workspace(db: Session, membership: Membership) -> None:
    """Exclui o workspace e tudo dele. Quem tinha ele como padrão ganha outro (um
    "Pessoal" novo, se ficar sem nenhum)."""
    workspace_id = membership.workspace.id
    member_ids = list(
        db.scalars(
            select(WorkspaceMember.user_id).where(WorkspaceMember.workspace_id == workspace_id)
        )
    )
    db.execute(delete(Workspace).where(Workspace.id == workspace_id))
    db.flush()
    db.expire_all()
    for user_id in member_ids:
        ensure_default(db, user_id)
    db.commit()


# --- membros ---------------------------------------------------------------------------


def list_members(db: Session, workspace_id: int) -> list[MemberRead]:
    rows = db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(WorkspaceMember.created_at, User.id)
    ).all()
    members = [
        MemberRead(
            user_id=user.id,
            full_name=user.full_name,
            email=user.email,
            role=member.role,
            joined_at=member.created_at,
        )
        for member, user in rows
    ]
    members.sort(key=lambda m: -ROLE_RANK[m.role])  # estável: dentro do papel, por entrada
    return members


def _member(db: Session, workspace_id: int, user_id: int) -> WorkspaceMember:
    member = db.get(WorkspaceMember, (workspace_id, user_id))
    if member is None:
        raise NotFoundError("membro não encontrado")
    return member


def _member_read(db: Session, member: WorkspaceMember) -> MemberRead:
    user = db.get_one(User, member.user_id)
    return MemberRead(
        user_id=user.id,
        full_name=user.full_name,
        email=user.email,
        role=member.role,
        joined_at=member.created_at,
    )


def change_role(db: Session, actor: Membership, user_id: int, role: WorkspaceRole) -> MemberRead:
    """Muda o papel de um membro. Só vale para quem está abaixo de você, e só para um
    papel também abaixo do seu (o dono pode promover a admin; um admin, a editor)."""
    target = _member(db, actor.workspace.id, user_id)
    if target.role == WorkspaceRole.OWNER:
        raise ConflictError("o dono só muda por transferência de posse")
    if not outranks(actor.role, target.role) or not outranks(actor.role, role):
        raise ForbiddenError("você só pode dar papéis abaixo do seu, a quem está abaixo de você")
    target.role = role
    db.commit()
    db.refresh(target)
    return _member_read(db, target)


def remove_member(db: Session, actor: Membership, user_id: int) -> None:
    """Remove um membro, ou a própria pessoa (sair do workspace). O dono não sai: precisa
    transferir a posse antes ou excluir o workspace."""
    leaving = user_id == actor.member.user_id
    target = actor.member if leaving else _member(db, actor.workspace.id, user_id)
    if leaving and target.role == WorkspaceRole.OWNER:
        raise ConflictError("o dono não pode sair: transfira a posse ou exclua o workspace")
    if not leaving and not (
        can(actor.role, WorkspaceRole.ADMIN) and outranks(actor.role, target.role)
    ):
        raise ForbiddenError("você só pode remover quem está abaixo de você")
    db.delete(target)
    # o salário de quem sai deixa de entrar na renda do workspace
    db.execute(
        delete(SalarySetting).where(
            SalarySetting.workspace_id == actor.workspace.id, SalarySetting.user_id == user_id
        )
    )
    db.flush()
    ensure_default(db, user_id)
    db.commit()


def transfer_ownership(db: Session, actor: Membership, user_id: int) -> Membership:
    """Passa a posse para outro membro; o antigo dono continua como admin."""
    if user_id == actor.member.user_id:
        raise ConflictError("você já é o dono deste workspace")
    target = _member(db, actor.workspace.id, user_id)
    actor.member.role = WorkspaceRole.ADMIN
    db.flush()  # o índice único parcial só aceita um dono por vez
    target.role = WorkspaceRole.OWNER
    db.commit()
    db.refresh(actor.member)
    return actor


# --- convites --------------------------------------------------------------------------


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _purge_expired(db: Session, workspace_id: int, now: datetime) -> None:
    db.execute(
        delete(WorkspaceInvite).where(
            WorkspaceInvite.workspace_id == workspace_id, WorkspaceInvite.expires_at <= now
        )
    )


def _invite_read(db: Session, invite: WorkspaceInvite) -> InviteRead:
    inviter = db.get(User, invite.invited_by_id) if invite.invited_by_id else None
    return InviteRead(
        id=invite.id,
        email=invite.email,
        role=invite.role,
        invited_by_name=inviter.full_name if inviter else None,
        expires_at=invite.expires_at,
        created_at=invite.created_at,
    )


def create_invite(
    db: Session, actor: Membership, data: InviteCreate, now: datetime
) -> InviteCreated:
    """Gera o convite e devolve o token, que só aparece aqui (o banco guarda o hash)."""
    if not outranks(actor.role, data.role):
        raise ForbiddenError("você só pode convidar para papéis abaixo do seu")
    workspace_id = actor.workspace.id
    already_member = db.scalar(
        select(WorkspaceMember.user_id)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id, User.email == data.email)
    )
    if already_member is not None:
        raise ConflictError("essa pessoa já participa do workspace")

    _purge_expired(db, workspace_id, now)
    # um convite novo para o mesmo e-mail substitui o anterior (o link antigo para de valer)
    db.execute(
        delete(WorkspaceInvite).where(
            WorkspaceInvite.workspace_id == workspace_id, WorkspaceInvite.email == data.email
        )
    )
    pending = db.scalar(
        select(func.count())
        .select_from(WorkspaceInvite)
        .where(WorkspaceInvite.workspace_id == workspace_id)
    )
    if (pending or 0) >= MAX_PENDING_INVITES:
        raise ConflictError(
            f"o workspace já tem {MAX_PENDING_INVITES} convites pendentes; revogue algum antes"
        )

    token = secrets.token_urlsafe(32)
    invite = WorkspaceInvite(
        workspace_id=workspace_id,
        email=data.email,
        role=data.role,
        token_hash=hash_token(token),
        invited_by_id=actor.member.user_id,
        expires_at=now + INVITE_TTL,
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)
    return InviteCreated(**_invite_read(db, invite).model_dump(), token=token)


def list_invites(db: Session, workspace_id: int, now: datetime) -> list[InviteRead]:
    _purge_expired(db, workspace_id, now)
    db.commit()
    invites = db.scalars(
        select(WorkspaceInvite)
        .where(WorkspaceInvite.workspace_id == workspace_id)
        .order_by(WorkspaceInvite.created_at.desc(), WorkspaceInvite.id.desc())
    )
    return [_invite_read(db, invite) for invite in invites]


def revoke_invite(db: Session, workspace_id: int, invite_id: int) -> None:
    result = db.execute(
        delete(WorkspaceInvite)
        .where(WorkspaceInvite.id == invite_id, WorkspaceInvite.workspace_id == workspace_id)
        .returning(WorkspaceInvite.id)
    )
    if result.first() is None:
        raise NotFoundError("convite não encontrado")
    db.commit()


def _valid_invite(db: Session, token: str, user: User, now: datetime) -> WorkspaceInvite:
    invite = db.scalar(
        select(WorkspaceInvite).where(WorkspaceInvite.token_hash == hash_token(token))
    )
    if invite is None or invite.expires_at <= now:
        raise NotFoundError("convite inválido ou expirado")
    if invite.email != user.email.lower():
        raise ForbiddenError(
            "este convite foi enviado para outro e-mail; entre com a conta convidada"
        )
    return invite


def preview_invite(db: Session, token: str, user: User, now: datetime) -> InvitePreview:
    invite = _valid_invite(db, token, user, now)
    read = _invite_read(db, invite)
    return InvitePreview(
        workspace_name=db.get_one(Workspace, invite.workspace_id).name,
        role=invite.role,
        invited_by_name=read.invited_by_name,
        email=invite.email,
        expires_at=invite.expires_at,
    )


def accept_invite(db: Session, token: str, user: User, now: datetime) -> Membership:
    """Entra no workspace do convite, que é apagado (vale uma vez só)."""
    return _join(db, _valid_invite(db, token, user, now), user)


def _email_confirmed(user: User) -> bool:
    # Só o Google confirma o e-mail: no cadastro com senha qualquer um digita o e-mail de
    # outra pessoa, e achar o convite pelo e-mail deixaria essa conta entrar sem o link.
    return user.google_sub is not None


def pending_invites(db: Session, user: User, now: datetime) -> list[PendingInvite]:
    """Convites para o e-mail da conta, para quem entrou com o Google.

    O login do Google sai do app e volta numa sessão nova, sem o link do convite: assim o
    convite aparece mesmo assim.
    """
    if not _email_confirmed(user):
        return []
    invites = db.scalars(
        select(WorkspaceInvite)
        .where(WorkspaceInvite.email == user.email.lower(), WorkspaceInvite.expires_at > now)
        .order_by(WorkspaceInvite.created_at.desc(), WorkspaceInvite.id.desc())
    )
    pending = []
    for invite in invites:
        if db.get(WorkspaceMember, (invite.workspace_id, user.id)) is not None:
            continue  # já entrou por outro caminho
        read = _invite_read(db, invite)
        pending.append(
            PendingInvite(
                id=invite.id,
                workspace_name=db.get_one(Workspace, invite.workspace_id).name,
                role=invite.role,
                invited_by_name=read.invited_by_name,
                expires_at=invite.expires_at,
            )
        )
    return pending


def accept_pending_invite(db: Session, invite_id: int, user: User, now: datetime) -> Membership:
    """Aceita pelo id um convite de `pending_invites` (mesmas regras do aceite pelo link)."""
    if not _email_confirmed(user):
        raise ForbiddenError("entre com o Google ou abra o link do convite para aceitar")
    invite = db.get(WorkspaceInvite, invite_id)
    if invite is None or invite.expires_at <= now or invite.email != user.email.lower():
        raise NotFoundError("convite inválido ou expirado")
    return _join(db, invite, user)


def _join(db: Session, invite: WorkspaceInvite, user: User) -> Membership:
    workspace_id, role = invite.workspace_id, invite.role
    # apagar com RETURNING garante que dois aceites ao mesmo tempo não passam os dois
    used = db.execute(
        delete(WorkspaceInvite).where(WorkspaceInvite.id == invite.id).returning(WorkspaceInvite.id)
    ).first()
    if used is None:  # pragma: no cover - corrida entre dois aceites
        raise NotFoundError("convite inválido ou expirado")
    if db.get(WorkspaceMember, (workspace_id, user.id)) is not None:
        db.commit()
        raise ConflictError("você já participa deste workspace")
    member = WorkspaceMember(workspace_id=workspace_id, user_id=user.id, role=role)
    db.add(member)
    db.flush()
    ensure_default(db, user.id)
    db.commit()
    db.refresh(member)
    return Membership(db.get_one(Workspace, workspace_id), member)
