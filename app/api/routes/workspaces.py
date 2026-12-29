from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession, Now, PathWorkspace, ensure_not_demo, ensure_role
from app.api.routes.notifications import Sender
from app.core.config import get_settings
from app.models.enums import WorkspaceRole
from app.schemas.workspace import (
    InviteCreate,
    InviteCreated,
    InvitePreview,
    InviteRead,
    InviteToken,
    MemberRead,
    MemberUpdate,
    OwnershipTransfer,
    PendingInvite,
    WorkspaceCreate,
    WorkspaceRead,
    WorkspaceUpdate,
)
from app.services import invite_email, workspaces
from app.services import rate_limit as rate_limits

router = APIRouter(prefix="/workspaces", tags=["workspaces"])
invites_router = APIRouter(prefix="/invites", tags=["workspaces"])

ADMIN_ONLY = "só o dono ou um admin pode fazer isso"
OWNER_ONLY = "só o dono pode fazer isso"
# A conta demo não participa de convites (quem entrasse no workspace dela teria os dados
# expostos, e vice-versa) e não mexe na estrutura dos workspaces (um visitante poderia
# excluir ou renomear o demo, ou tirá-lo do workspace compartilhado, para todos os outros).
DEMO_INVITES = "a conta demo é pública e não participa de convites"
DEMO_WORKSPACES = "a conta demo é pública e não cria, altera nem sai de workspaces"


@router.get("", response_model=list[WorkspaceRead])
def list_workspaces(db: DbSession, user: CurrentUser) -> list[WorkspaceRead]:
    """Workspaces de que você participa, com o seu papel em cada um (o padrão primeiro).

    Para agir em um deles, mande o `id` no cabeçalho `X-Workspace-Id` das outras rotas.
    """
    return [m.to_read() for m in workspaces.list_memberships(db, user.id)]


@router.post("", response_model=WorkspaceRead, status_code=status.HTTP_201_CREATED)
def create_workspace(data: WorkspaceCreate, db: DbSession, user: CurrentUser) -> WorkspaceRead:
    """Cria um workspace novo (ex.: "Casa"), com você como dono e as categorias e regras
    padrão. Os dados dele ficam separados dos outros workspaces."""
    ensure_not_demo(user, DEMO_WORKSPACES)
    return workspaces.create_workspace(db, user.id, data.name).to_read()


@router.patch("/{workspace_id}", response_model=WorkspaceRead)
def rename_workspace(data: WorkspaceUpdate, db: DbSession, ws: PathWorkspace) -> WorkspaceRead:
    """Renomeia o workspace (dono ou admin)."""
    ensure_not_demo(ws.user, DEMO_WORKSPACES)
    ensure_role(ws, WorkspaceRole.ADMIN, ADMIN_ONLY)
    return workspaces.rename_workspace(db, ws.membership, data.name).to_read()


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(db: DbSession, ws: PathWorkspace) -> Response:
    """Exclui o workspace e todos os dados dele, sem volta (só o dono). Quem tinha este
    workspace como padrão passa a abrir outro, e quem fica sem nenhum (inclusive o dono,
    se era o único dele) ganha um workspace "Pessoal" novo, vazio."""
    ensure_not_demo(ws.user, DEMO_WORKSPACES)
    ensure_role(ws, WorkspaceRole.OWNER, OWNER_ONLY)
    workspaces.delete_workspace(db, ws.membership)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{workspace_id}/default", response_model=WorkspaceRead)
def set_default_workspace(db: DbSession, ws: PathWorkspace) -> WorkspaceRead:
    """Torna este o seu workspace padrão: o usado quando a requisição não manda
    `X-Workspace-Id`."""
    ensure_not_demo(ws.user, DEMO_WORKSPACES)
    return workspaces.set_default(db, ws.membership).to_read()


@router.post("/{workspace_id}/transfer", response_model=WorkspaceRead)
def transfer_ownership(data: OwnershipTransfer, db: DbSession, ws: PathWorkspace) -> WorkspaceRead:
    """Passa a posse para outro membro (só o dono). Você continua como admin."""
    ensure_not_demo(ws.user, DEMO_WORKSPACES)
    ensure_role(ws, WorkspaceRole.OWNER, OWNER_ONLY)
    return workspaces.transfer_ownership(db, ws.membership, data.user_id).to_read()


@router.get("/{workspace_id}/members", response_model=list[MemberRead])
def list_members(db: DbSession, ws: PathWorkspace) -> list[MemberRead]:
    """Quem participa do workspace e com que papel (qualquer membro vê)."""
    return workspaces.list_members(db, ws.id)


@router.patch("/{workspace_id}/members/{user_id}", response_model=MemberRead)
def change_member_role(
    user_id: int, data: MemberUpdate, db: DbSession, ws: PathWorkspace
) -> MemberRead:
    """Muda o papel de um membro. Você só muda quem está abaixo de você, e só para um
    papel também abaixo do seu: o dono pode promover a admin; um admin, a editor."""
    ensure_not_demo(ws.user, DEMO_WORKSPACES)
    ensure_role(ws, WorkspaceRole.ADMIN, ADMIN_ONLY)
    return workspaces.change_role(db, ws.membership, user_id, data.role)


@router.delete("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(user_id: int, db: DbSession, ws: PathWorkspace) -> Response:
    """Remove um membro (dono ou admin, para quem está abaixo). Com o seu próprio id,
    você sai do workspace; o dono precisa transferir a posse antes. Quem fica sem nenhum
    workspace ganha um "Pessoal" novo, vazio."""
    ensure_not_demo(ws.user, DEMO_WORKSPACES)
    workspaces.remove_member(db, ws.membership, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{workspace_id}/invites",
    response_model=InviteCreated,
    status_code=status.HTTP_201_CREATED,
    responses={429: {"description": "Muitos convites; veja o Retry-After"}},
)
def create_invite(
    data: InviteCreate, db: DbSession, ws: PathWorkspace, now: Now, sender: Sender
) -> InviteCreated:
    """Gera um convite para o e-mail informado (dono ou admin), válido por 7 dias.

    O link também vai por e-mail para a pessoa quando o envio está configurado
    (`email_sent`; senão `email_note` diz o motivo e o link vai à mão, montado com o
    `token`). Só a conta com esse e-mail aceita, uma vez só. Convidar de novo o mesmo
    e-mail troca o link.
    """
    ensure_not_demo(ws.user, DEMO_INVITES)
    ensure_role(ws, WorkspaceRole.ADMIN, ADMIN_ONLY)
    if get_settings().rate_limit_enabled:
        rate_limits.hit(db, rate_limits.INVITE_PER_USER, str(ws.user.id))
    created = workspaces.create_invite(db, ws.membership, data, now)
    email = invite_email.render(
        to=created.email,
        token=created.token,
        workspace=ws.membership.workspace.name,
        inviter=ws.user.full_name,
        role=created.role,
        expires_at=created.expires_at,
    )
    note = invite_email.send(sender, email)
    return created.model_copy(update={"email_sent": note is None, "email_note": note})


@router.get("/{workspace_id}/invites", response_model=list[InviteRead])
def list_invites(db: DbSession, ws: PathWorkspace, now: Now) -> list[InviteRead]:
    """Convites ainda pendentes (dono ou admin)."""
    ensure_role(ws, WorkspaceRole.ADMIN, ADMIN_ONLY)
    return workspaces.list_invites(db, ws.id, now)


@router.delete("/{workspace_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invite(invite_id: int, db: DbSession, ws: PathWorkspace) -> Response:
    """Cancela um convite: o link para de valer (dono ou admin)."""
    ensure_not_demo(ws.user, DEMO_INVITES)
    ensure_role(ws, WorkspaceRole.ADMIN, ADMIN_ONLY)
    workspaces.revoke_invite(db, ws.id, invite_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# O token vai no corpo, não na URL, para não ficar nos logs de acesso.
@invites_router.post("/preview", response_model=InvitePreview)
def preview_invite(data: InviteToken, db: DbSession, user: CurrentUser, now: Now) -> InvitePreview:
    """Mostra para onde o convite leva, sem aceitar (precisa estar logado com o e-mail
    convidado)."""
    ensure_not_demo(user, DEMO_INVITES)
    return workspaces.preview_invite(db, data.token, user, now)


@invites_router.post("/accept", response_model=WorkspaceRead)
def accept_invite(data: InviteToken, db: DbSession, user: CurrentUser, now: Now) -> WorkspaceRead:
    """Aceita o convite e entra no workspace com o papel dado nele."""
    ensure_not_demo(user, DEMO_INVITES)
    return workspaces.accept_invite(db, data.token, user, now).to_read()


@invites_router.get("/mine", response_model=list[PendingInvite])
def my_invites(db: DbSession, user: CurrentUser, now: Now) -> list[PendingInvite]:
    """Convites pendentes para o seu e-mail, sem precisar do link.

    Só para contas ligadas ao Google, que confirmam o e-mail; nas outras volta vazio (o
    convite continua valendo pelo link).
    """
    return workspaces.pending_invites(db, user, now)


@invites_router.post("/{invite_id}/accept", response_model=WorkspaceRead)
def accept_my_invite(invite_id: int, db: DbSession, user: CurrentUser, now: Now) -> WorkspaceRead:
    """Aceita um convite de `GET /invites/mine` (conta ligada ao Google)."""
    ensure_not_demo(user, DEMO_INVITES)
    return workspaces.accept_pending_invite(db, invite_id, user, now).to_read()
