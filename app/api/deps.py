import datetime as dt
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.enums import WorkspaceRole
from app.models.user import User
from app.services import admin, workspaces
from app.services import rate_limit as rate_limits
from app.services.workspaces import Membership

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(db: DbSession, token: Annotated[str, Depends(oauth2_scheme)]) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="credenciais inválidas",
        headers={"WWW-Authenticate": "Bearer"},
    )
    claims = decode_access_token(token)
    if claims is None or not claims.subject.isdigit():
        raise credentials_error
    user = db.get(User, int(claims.subject))
    if user is None or not user.is_active:
        raise credentials_error
    # tokens emitidos antes de a conta mudar de credencial não valem mais
    if user.tokens_valid_after is not None and claims.issued_at < int(
        user.tokens_valid_after.timestamp()
    ):
        raise credentials_error
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


class WorkspaceContext:
    """O workspace em que a requisição age, quem está agindo e com que papel."""

    def __init__(self, user: User, membership: Membership) -> None:
        self.user = user
        self.membership = membership
        self.id = membership.workspace.id
        self.role = membership.role


def get_workspace(
    db: DbSession,
    user: CurrentUser,
    workspace_id: Annotated[
        int | None,
        Header(
            alias="X-Workspace-Id",
            description="Workspace em que agir. Sem ele, vale o seu workspace padrão.",
        ),
    ] = None,
) -> WorkspaceContext:
    membership = workspaces.get_membership(db, user.id, workspace_id)
    if membership is None:
        # 404 e não 403: quem não é membro nem fica sabendo que o workspace existe
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="workspace não encontrado")
    return WorkspaceContext(user, membership)


def require_role(needed: WorkspaceRole) -> Any:
    """Dependência: o workspace atual, exigindo pelo menos o papel `needed`."""

    def dependency(
        context: Annotated[WorkspaceContext, Depends(get_workspace)],
    ) -> WorkspaceContext:
        if not workspaces.can(context.role, needed):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail=f"seu papel neste workspace ({context.role}) não permite esta ação",
            )
        return context

    return Depends(dependency)


def get_path_workspace(workspace_id: int, db: DbSession, user: CurrentUser) -> WorkspaceContext:
    """Para as rotas /workspaces/{workspace_id}/...: o workspace vem do caminho."""
    membership = workspaces.get_membership(db, user.id, workspace_id)
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="workspace não encontrado")
    return WorkspaceContext(user, membership)


def ensure_role(context: WorkspaceContext, needed: WorkspaceRole, detail: str) -> None:
    if not workspaces.can(context.role, needed):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=detail)


def ensure_not_demo(user: User, detail: str) -> None:
    """A conta demo é pública: o que ela faz, todo visitante vê. Barra o que exporia os
    dados de alguém a todos os visitantes ou estragaria o demo para os outros."""
    if user.email == get_settings().demo_email:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=detail)


def get_system_admin(user: CurrentUser) -> User:
    """Administração do sistema inteiro (ADMIN_EMAILS), não de um workspace."""
    if not admin.is_admin(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="acesso restrito à administração do sistema"
        )
    return user


SystemAdmin = Annotated[User, Depends(get_system_admin)]


PathWorkspace = Annotated[WorkspaceContext, Depends(get_path_workspace)]

# Leitura: qualquer membro. Escrita: editor para cima. Membros e convites: admin para cima.
CurrentWorkspace = Annotated[WorkspaceContext, Depends(get_workspace)]
EditorWorkspace = Annotated[WorkspaceContext, require_role(WorkspaceRole.EDITOR)]
AdminWorkspace = Annotated[WorkspaceContext, require_role(WorkspaceRole.ADMIN)]


def get_today() -> dt.date:
    """Data de referência dos relatórios (sobrescrita nos testes)."""
    return dt.date.today()


Today = Annotated[dt.date, Depends(get_today)]


def get_now() -> dt.datetime:
    """Instante atual em UTC, usado na validade dos convites e nos totais da administração
    (sobrescrito nos testes)."""
    return dt.datetime.now(dt.UTC)


Now = Annotated[dt.datetime, Depends(get_now)]


def get_client_ip(request: Request) -> str:
    """IP do cliente. Só confia no X-Forwarded-For atrás de um proxy conhecido (Vercel)."""
    settings = get_settings()
    if settings.trust_proxy_headers or settings.vercel:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


ClientIp = Annotated[str, Depends(get_client_ip)]


def rate_limit(limit: rate_limits.Limit) -> Any:
    """Dependência de rota: aplica `limit` por IP."""

    def dependency(db: DbSession, ip: ClientIp) -> None:
        if get_settings().rate_limit_enabled:
            rate_limits.hit(db, limit, ip)

    return Depends(dependency)
