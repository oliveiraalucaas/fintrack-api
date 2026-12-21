import datetime as dt
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.services import rate_limit as rate_limits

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


def get_today() -> dt.date:
    """Data de referência dos relatórios (sobrescrita nos testes)."""
    return dt.date.today()


Today = Annotated[dt.date, Depends(get_today)]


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
