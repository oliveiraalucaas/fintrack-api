from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings

password_hash = PasswordHash.recommended()  # Argon2id

# Hash usado quando o e-mail não existe, para o login levar o mesmo tempo
# nos dois casos e não revelar quais e-mails estão cadastrados.
_DUMMY_HASH = password_hash.hash("dummy-password-for-timing")


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    if hashed is None:
        password_hash.verify(password, _DUMMY_HASH)
        return False
    return password_hash.verify(password, hashed)


def create_access_token(subject: str, expires_delta: timedelta | None = None) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=settings.access_token_expire_minutes))
    payload = {"sub": subject, "iat": now, "exp": expire, "type": "access"}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


@dataclass(frozen=True)
class AccessTokenClaims:
    subject: str
    issued_at: int  # segundos desde a época


def decode_access_token(token: str) -> AccessTokenClaims | None:
    """Devolve `sub` e `iat` do token, ou None se ele for inválido, expirado ou de outro tipo."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.PyJWTError:
        return None
    if payload.get("type") != "access":
        return None
    subject = payload.get("sub")
    issued_at = payload.get("iat")
    if not isinstance(subject, str) or not isinstance(issued_at, int):
        return None
    return AccessTokenClaims(subject=subject, issued_at=issued_at)
