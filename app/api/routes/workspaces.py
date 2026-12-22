from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, DbSession
from app.models.enums import WorkspaceRole
from app.schemas.workspace import WorkspaceCreate, WorkspaceRead, WorkspaceUpdate
from app.services import workspaces

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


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
    return workspaces.create_workspace(db, user.id, data.name).to_read()


@router.patch(
    "/{workspace_id}",
    response_model=WorkspaceRead,
    responses={403: {"description": "Só dono ou admin renomeia"}, 404: {}},
)
def rename_workspace(
    workspace_id: int, data: WorkspaceUpdate, db: DbSession, user: CurrentUser
) -> WorkspaceRead:
    membership = workspaces.get_membership(db, user.id, workspace_id)
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="workspace não encontrado")
    if not workspaces.can(membership.role, WorkspaceRole.ADMIN):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="só o dono ou um admin pode renomear o workspace"
        )
    return workspaces.rename_workspace(db, membership, data.name).to_read()
