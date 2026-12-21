"""Validação do ID token do Google (OpenID Connect).

A interface faz o login no Google e manda para a API só o ID token. A API confere a
assinatura com as chaves públicas do Google, o emissor, a validade e se o token foi
emitido para o nosso client ID (`aud`). Sem isso, qualquer token do Google, até de
outro site, serviria para entrar.
"""

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

import jwt

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
MAX_NAME_LENGTH = 120


class InvalidGoogleTokenError(Exception):
    """Token inválido, expirado, de outro app ou sem e-mail verificado."""


class GoogleUnavailableError(Exception):
    """Não foi possível buscar as chaves públicas do Google."""


class SigningKeyResolver(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> Any: ...


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    name: str


@lru_cache
def google_jwks_client() -> jwt.PyJWKClient:
    # as chaves ficam em cache na instância; o Google as troca a cada poucos dias
    return jwt.PyJWKClient(GOOGLE_JWKS_URL, cache_keys=True, lifespan=3600, timeout=10)


def verify_google_id_token(token: str, client_id: str, keys: SigningKeyResolver) -> GoogleIdentity:
    try:
        signing_key = keys.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=client_id,
            options={"require": ["iss", "sub", "aud", "exp", "iat"]},
            leeway=30,
        )
    except jwt.PyJWKClientConnectionError as exc:
        raise GoogleUnavailableError from exc
    except jwt.PyJWTError as exc:
        raise InvalidGoogleTokenError(str(exc)) from exc

    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise InvalidGoogleTokenError("emissor inválido")
    email = claims.get("email")
    if not isinstance(email, str) or "@" not in email:
        raise InvalidGoogleTokenError("token sem e-mail")
    # sem e-mail verificado, alguém poderia entrar na conta de outra pessoa
    if claims.get("email_verified") not in (True, "true"):
        raise InvalidGoogleTokenError("e-mail não verificado pelo Google")
    sub = claims["sub"]
    if not isinstance(sub, str) or not sub:
        raise InvalidGoogleTokenError("token sem sub")

    email = email.strip().lower()
    name = str(claims.get("name") or "").strip() or email.split("@")[0]
    return GoogleIdentity(sub=sub, email=email, name=name[:MAX_NAME_LENGTH])
