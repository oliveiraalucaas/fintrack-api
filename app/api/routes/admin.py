from fastapi import APIRouter

from app.api.deps import DbSession, Now, SystemAdmin
from app.schemas.admin import SystemStats
from app.services import admin

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get(
    "/stats",
    response_model=SystemStats,
    responses={403: {"description": "Só para a administração do sistema (ADMIN_EMAILS)"}},
)
def system_stats(db: DbSession, _: SystemAdmin, now: Now) -> SystemStats:
    """Totais do sistema inteiro, sem a demo pública: contas, workspaces, lançamentos e
    importações. Só contagens, nunca o conteúdo de ninguém.

    Liberado para quem entra com o Google usando um dos e-mails de `ADMIN_EMAILS`.
    """
    return admin.system_stats(db, now)
