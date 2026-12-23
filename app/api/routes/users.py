from fastapi import APIRouter, HTTPException, Response, status

from app.api.deps import CurrentUser, DbSession
from app.core.config import get_settings
from app.schemas.user import MeRead, UserRead
from app.services import admin, users

router = APIRouter(prefix="/users", tags=["users"])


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
