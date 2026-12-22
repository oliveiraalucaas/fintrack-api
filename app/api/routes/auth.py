from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import ClientIp, DbSession, rate_limit
from app.core.config import get_settings
from app.core.google import (
    GoogleUnavailableError,
    InvalidGoogleTokenError,
    SigningKeyResolver,
    google_jwks_client,
    verify_google_id_token,
)
from app.core.security import create_access_token
from app.schemas.auth import GoogleLogin, GoogleToken, Token
from app.schemas.user import UserCreate, UserRead
from app.services import rate_limit as rate_limits
from app.services import users

router = APIRouter(prefix="/auth", tags=["auth"])


def get_google_keys() -> SigningKeyResolver:
    """Chaves públicas do Google (trocadas nos testes)."""
    return google_jwks_client()


def _token_for(user_id: int) -> Token:
    settings = get_settings()
    return Token(
        access_token=create_access_token(str(user_id)),
        expires_in=settings.access_token_expire_minutes * 60,
    )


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
    return _token_for(user.id)


@router.post(
    "/google",
    response_model=GoogleToken,
    dependencies=[rate_limit(rate_limits.GOOGLE_LOGIN_PER_IP)],
    responses={
        401: {"description": "ID token inválido, expirado, de outro app ou sem e-mail verificado"},
        403: {"description": "Conta desativada"},
        409: {"description": "E-mail já ligado a outra conta Google"},
        429: {"description": "Muitas tentativas; veja o Retry-After"},
        503: {"description": "Login com o Google não configurado ou Google fora do ar"},
    },
)
def login_google(
    data: GoogleLogin,
    db: DbSession,
    keys: Annotated[SigningKeyResolver, Depends(get_google_keys)],
) -> GoogleToken:
    """Login com o Google: recebe o **ID token** do Google e devolve o JWT da API.

    Cria a conta no primeiro acesso. Se já existir uma conta com senha no mesmo e-mail,
    ela é ligada ao Google e passa a entrar só por ele (a senha antiga deixa de valer,
    porque o cadastro com senha não confirma o e-mail).
    """
    client_id = get_settings().google_client_id
    if not client_id:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="login com o Google não está configurado"
        )
    try:
        identity = verify_google_id_token(data.id_token, client_id, keys)
    except InvalidGoogleTokenError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="token do Google inválido ou expirado",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except GoogleUnavailableError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="não foi possível validar com o Google"
        ) from exc
    try:
        result = users.login_with_google(db, identity)
    except users.GoogleAccountConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="este e-mail já está ligado a outra conta Google"
        ) from exc
    except users.InactiveUserError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="conta desativada") from exc
    token = _token_for(result.user.id)
    return GoogleToken(**token.model_dump(), account_linked=result.linked)
