from fastapi import APIRouter, HTTPException, Response, status

from app.api.deps import CurrentUser, DbSession
from app.core.config import get_settings
from app.schemas.user import UserRead
from app.services import users

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserRead)
def read_me(current_user: CurrentUser) -> UserRead:
    """Dados do usuário autenticado."""
    return UserRead.model_validate(current_user)


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={403: {"description": "A conta demo não pode ser excluída"}},
)
def delete_me(db: DbSession, current_user: CurrentUser) -> Response:
    """Exclui a sua conta e os workspaces de que você é dono, sem volta.

    Apaga, nesses workspaces, contas, transações, importações, categorias, regras,
    orçamentos, planejamento e salário. Os tokens emitidos deixam de valer.
    """
    if current_user.email == get_settings().demo_email:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="a conta demo é pública e não pode ser excluída"
        )
    users.delete_user(db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
