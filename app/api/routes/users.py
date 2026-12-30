from fastapi import APIRouter, HTTPException, Response, status

from app.api.deps import CurrentUser, DbSession, ensure_not_demo
from app.core.config import get_settings
from app.schemas.dashboard import DashboardLayout, DashboardLayoutRead
from app.schemas.user import MeRead, UserRead
from app.services import admin, dashboard, users

router = APIRouter(prefix="/users", tags=["users"])

DEMO_LAYOUT = "a conta demo é pública: o layout do Painel dela não muda"


@router.get("/me", response_model=MeRead)
def read_me(current_user: CurrentUser) -> MeRead:
    """Dados do usuário autenticado, e se ele é da administração do sistema."""
    data = UserRead.model_validate(current_user).model_dump()
    return MeRead(**data, is_admin=admin.is_admin(current_user))


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"description": "A conta demo não pode ser excluída"},
        409: {"description": "Você é dono de um workspace com outros membros"},
    },
)
def delete_me(db: DbSession, current_user: CurrentUser) -> Response:
    """Exclui a sua conta e os workspaces de que você é dono, sem volta.

    Apaga, nesses workspaces, contas, transações, importações, categorias, regras,
    orçamentos, planejamento e salário. Nos workspaces de outras pessoas você sai, e o que
    lançou lá continua, sem o seu nome. Os tokens emitidos deixam de valer.

    Se você for dono de um workspace com outros membros, responde 409: transfira a posse
    ou remova os membros antes.
    """
    if current_user.email == get_settings().demo_email:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="a conta demo é pública e não pode ser excluída"
        )
    users.delete_user(db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/dashboard", response_model=DashboardLayoutRead)
def read_dashboard(current_user: CurrentUser) -> DashboardLayoutRead:
    """Quadros e números do Painel, na ordem; o padrão para quem nunca personalizou."""
    return dashboard.get_layout(current_user)


@router.put(
    "/me/dashboard",
    response_model=DashboardLayoutRead,
    responses={403: {"description": "A conta demo não guarda layout"}},
)
def save_dashboard(
    data: DashboardLayout, db: DbSession, current_user: CurrentUser
) -> DashboardLayoutRead:
    """Guarda o layout do Painel desta pessoa (vale no computador e no celular)."""
    ensure_not_demo(current_user, DEMO_LAYOUT)
    return dashboard.save_layout(db, current_user, data)


@router.delete(
    "/me/dashboard",
    response_model=DashboardLayoutRead,
    responses={403: {"description": "A conta demo não guarda layout"}},
)
def reset_dashboard(db: DbSession, current_user: CurrentUser) -> DashboardLayoutRead:
    """Volta o Painel ao padrão e devolve o layout padrão."""
    ensure_not_demo(current_user, DEMO_LAYOUT)
    return dashboard.reset_layout(db, current_user)
