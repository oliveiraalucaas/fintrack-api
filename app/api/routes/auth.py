from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import ClientIp, DbSession, rate_limit
from app.core.config import get_settings
from app.core.security import create_access_token
from app.schemas.auth import Token
from app.schemas.user import UserCreate, UserRead
from app.services import rate_limit as rate_limits
from app.services import users

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[rate_limit(rate_limits.REGISTER_PER_IP)],
    responses={429: {"description": "Muitos cadastros deste IP; veja o Retry-After"}},
)
def register(data: UserCreate, db: DbSession) -> UserRead:
    """Cria uma conta. A senha precisa ter pelo menos 8 caracteres, com letras e números."""
    try:
        user = users.create_user(db, data)
    except users.EmailAlreadyRegisteredError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="e-mail já cadastrado") from exc
    return UserRead.model_validate(user)


@router.post(
    "/login",
    response_model=Token,
    responses={429: {"description": "Muitas tentativas; veja o Retry-After"}},
)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession, ip: ClientIp
) -> Token:
    """Login com e-mail (campo `username`) e senha. Devolve um JWT do tipo Bearer.

    Limites: 10 tentativas por minuto por IP e 30 a cada 15 minutos por e-mail.
    """
    if get_settings().rate_limit_enabled:
        rate_limits.hit(db, rate_limits.LOGIN_PER_IP, ip)
        rate_limits.hit(db, rate_limits.LOGIN_PER_ACCOUNT, form.username.strip().lower())
    user = users.authenticate(db, form.username, form.password)
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="e-mail ou senha incorretos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    settings = get_settings()
    return Token(
        access_token=create_access_token(str(user.id)),
        expires_in=settings.access_token_expire_minutes * 60,
    )
