"""Login com o Google: os tokens são assinados aqui com uma chave RSA de teste, e a API
os valida pelo mesmo caminho de produção (assinatura, aud, iss, exp, e-mail verificado)."""

import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.routes.auth import get_google_keys
from app.core.config import get_settings
from app.core.google import (
    GoogleIdentity,
    GoogleUnavailableError,
    InvalidGoogleTokenError,
    verify_google_id_token,
)
from app.core.security import create_access_token
from app.main import app
from app.models.category import Category
from app.models.user import User
from app.services import users
from tests.conftest import DEFAULT_PASSWORD, workspace_of

CLIENT_ID = "fintrack-teste.apps.googleusercontent.com"
GOOGLE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeKeys:
    """Faz o papel do PyJWKClient: devolve a chave pública do 'Google' de teste."""

    def __init__(self) -> None:
        self.error: Exception | None = None

    def get_signing_key_from_jwt(self, token: str) -> Any:
        if self.error:
            raise self.error
        return SimpleNamespace(key=GOOGLE_KEY.public_key())


def google_token(key: Any = GOOGLE_KEY, **overrides: Any) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "google-123",
        "email": "Carla@Gmail.com",
        "email_verified": True,
        "name": "Carla Dias",
        "iat": now,
        "exp": now + 3600,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256")


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeKeys]:
    fake = FakeKeys()
    monkeypatch.setattr(get_settings(), "google_client_id", CLIENT_ID)
    app.dependency_overrides[get_google_keys] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_google_keys, None)


def google_login(client: TestClient, token: str):  # type: ignore[no-untyped-def]
    return client.post("/auth/google", json={"id_token": token})


def me(client: TestClient, access_token: str):  # type: ignore[no-untyped-def]
    return client.get("/users/me", headers={"Authorization": f"Bearer {access_token}"})


# ---------- primeiro acesso ----------


def test_first_google_login_creates_account(
    client: TestClient, db: Session, keys: FakeKeys
) -> None:
    response = google_login(client, google_token())

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["account_linked"] is False
    profile = me(client, body["access_token"]).json()
    assert profile["email"] == "carla@gmail.com"
    assert profile["full_name"] == "Carla Dias"

    user = db.scalar(select(User).where(User.email == "carla@gmail.com"))
    assert user is not None
    assert user.google_sub == "google-123"
    assert user.hashed_password is None
    # conta nova pelo Google recebe as mesmas categorias padrão do cadastro
    assert (
        db.scalars(select(Category).where(Category.workspace_id == workspace_of(db, user))).first()
        is not None
    )


def test_second_google_login_reuses_account(
    client: TestClient, db: Session, keys: FakeKeys
) -> None:
    first = google_login(client, google_token()).json()
    second = google_login(client, google_token(email="carla.nova@gmail.com")).json()

    # o `sub` é o que identifica a conta Google, mesmo se o e-mail mudar no Google
    assert (
        me(client, first["access_token"]).json()["id"]
        == (me(client, second["access_token"]).json()["id"])
    )
    assert len(db.scalars(select(User)).all()) == 1


def test_name_falls_back_to_email_prefix(client: TestClient, keys: FakeKeys) -> None:
    body = google_login(client, google_token(name=None)).json()

    assert me(client, body["access_token"]).json()["full_name"] == "carla"


def test_password_login_refused_for_google_only_account(client: TestClient, keys: FakeKeys) -> None:
    google_login(client, google_token())

    response = client.post(
        "/auth/login", data={"username": "carla@gmail.com", "password": DEFAULT_PASSWORD}
    )

    assert response.status_code == 401


# ---------- conta com senha no mesmo e-mail ----------


def test_links_existing_password_account_by_email(
    client: TestClient, db: Session, keys: FakeKeys, make_user: Callable[..., User]
) -> None:
    user = make_user(email="carla@gmail.com")

    response = google_login(client, google_token())

    assert response.status_code == 200
    assert response.json()["account_linked"] is True
    assert me(client, response.json()["access_token"]).json()["id"] == user.id
    assert len(db.scalars(select(User)).all()) == 1  # continua uma conta por e-mail
    db.refresh(user)
    assert user.google_sub == "google-123"


def test_linking_disables_old_password(
    client: TestClient, keys: FakeKeys, make_user: Callable[..., User]
) -> None:
    """Quem cadastrou o e-mail com senha pode não ser o dono dele: a senha deixa de valer."""
    make_user(email="carla@gmail.com")
    google_login(client, google_token())

    response = client.post(
        "/auth/login", data={"username": "carla@gmail.com", "password": DEFAULT_PASSWORD}
    )

    assert response.status_code == 401


def test_linking_revokes_tokens_issued_before(
    client: TestClient, keys: FakeKeys, make_user: Callable[..., User]
) -> None:
    user = make_user(email="carla@gmail.com")
    old_token = create_access_token(str(user.id))
    # o token antigo precisa ser de um segundo anterior (o `iat` tem precisão de segundos)
    old_token = jwt.encode(
        {**jwt.decode(old_token, options={"verify_signature": False}), "iat": int(time.time()) - 5},
        get_settings().secret_key,
        algorithm=get_settings().jwt_algorithm,
    )
    assert me(client, old_token).status_code == 200

    new_token = google_login(client, google_token()).json()["access_token"]

    assert me(client, old_token).status_code == 401
    assert me(client, new_token).status_code == 200


def test_relogin_after_link_is_not_reported_as_link(
    client: TestClient, keys: FakeKeys, make_user: Callable[..., User]
) -> None:
    make_user(email="carla@gmail.com")
    google_login(client, google_token())

    assert google_login(client, google_token()).json()["account_linked"] is False


def test_email_of_other_google_account_conflicts(
    client: TestClient, keys: FakeKeys, make_user: Callable[..., User]
) -> None:
    google_login(client, google_token())

    response = google_login(client, google_token(sub="google-999"))

    assert response.status_code == 409


def test_inactive_account_is_refused(
    client: TestClient, db: Session, keys: FakeKeys, make_user: Callable[..., User]
) -> None:
    user = make_user(email="carla@gmail.com")
    user.is_active = False
    db.commit()

    response = google_login(client, google_token())

    assert response.status_code == 403
    db.refresh(user)
    assert user.google_sub is None  # não liga a conta desativada


def test_inactive_google_account_is_refused(
    client: TestClient, db: Session, keys: FakeKeys
) -> None:
    google_login(client, google_token())
    user = db.scalar(select(User).where(User.google_sub == "google-123"))
    assert user is not None
    user.is_active = False
    db.commit()

    assert google_login(client, google_token()).status_code == 403


# ---------- validação do token ----------


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(google_token(key=OTHER_KEY), id="assinado-por-outra-chave"),
        pytest.param(google_token(aud="outro-app.apps.googleusercontent.com"), id="outro-app"),
        pytest.param(google_token(iss="https://evil.example.com"), id="outro-emissor"),
        pytest.param(
            google_token(exp=int(time.time()) - 120, iat=int(time.time()) - 3720), id="expirado"
        ),
        pytest.param(google_token(email_verified=False), id="email-nao-verificado"),
        pytest.param(google_token(email_verified=None), id="sem-email-verified"),
        pytest.param(google_token(email=None), id="sem-email"),
        pytest.param(google_token(sub=None), id="sem-sub"),
        pytest.param(google_token(sub=""), id="sub-vazio"),
        pytest.param("x" * 40, id="lixo"),
    ],
)
def test_invalid_tokens_are_rejected(
    client: TestClient, db: Session, keys: FakeKeys, token: str
) -> None:
    response = google_login(client, token)

    assert response.status_code == 401
    assert db.scalars(select(User)).first() is None


def test_hs256_token_signed_with_public_key_is_rejected(client: TestClient, keys: FakeKeys) -> None:
    """Ataque clássico de confusão de algoritmo: só RS256 é aceito."""
    claims = jwt.decode(google_token(), options={"verify_signature": False})
    forged = jwt.encode(claims, "segredo-qualquer-com-32-caracteres!!", algorithm="HS256")

    assert google_login(client, forged).status_code == 401


def test_accepts_string_email_verified_and_issuer_without_scheme() -> None:
    token = google_token(email_verified="true", iss="accounts.google.com")

    identity = verify_google_id_token(token, CLIENT_ID, FakeKeys())

    assert identity == GoogleIdentity(sub="google-123", email="carla@gmail.com", name="Carla Dias")


def test_long_name_is_truncated() -> None:
    identity = verify_google_id_token(google_token(name="A" * 300), CLIENT_ID, FakeKeys())

    assert len(identity.name) == 120


def test_google_down_returns_503(client: TestClient, keys: FakeKeys) -> None:
    keys.error = jwt.PyJWKClientConnectionError("sem rede")

    response = google_login(client, google_token())

    assert response.status_code == 503


def test_unavailable_error_maps_from_connection_error() -> None:
    fake = FakeKeys()
    fake.error = jwt.PyJWKClientConnectionError("sem rede")

    with pytest.raises(GoogleUnavailableError):
        verify_google_id_token(google_token(), CLIENT_ID, fake)
    fake.error = jwt.PyJWKClientError("kid desconhecido")
    with pytest.raises(InvalidGoogleTokenError):
        verify_google_id_token(google_token(), CLIENT_ID, fake)


def test_not_configured_returns_503(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "google_client_id", None)

    response = google_login(client, google_token())

    assert response.status_code == 503
    assert response.json()["detail"] == "login com o Google não está configurado"


def test_rejects_tiny_payload(client: TestClient, keys: FakeKeys) -> None:
    assert google_login(client, "curto").status_code == 422


def test_google_login_is_rate_limited(client: TestClient, keys: FakeKeys) -> None:
    for _ in range(10):
        assert google_login(client, "x" * 40).status_code == 401

    response = google_login(client, google_token())

    assert response.status_code == 429
    assert "retry-after" in response.headers


# ---------- serviço e banco ----------


def test_race_on_create_retries_and_finds_account(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dois primeiros logins ao mesmo tempo: o segundo acha a conta criada pelo primeiro."""
    identity = GoogleIdentity(sub="google-123", email="carla@gmail.com", name="Carla Dias")
    winner = users.login_with_google(db, identity).user
    real_find = users._find_or_link_google
    calls = {"n": 0}

    def find_misses_once(session: Session, ident: GoogleIdentity) -> Any:
        calls["n"] += 1
        return None if calls["n"] == 1 else real_find(session, ident)

    monkeypatch.setattr(users, "_find_or_link_google", find_misses_once)

    result = users.login_with_google(db, identity)

    assert result.user.id == winner.id
    assert calls["n"] == 2


def test_persistent_integrity_error_is_raised(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    identity = GoogleIdentity(sub="google-123", email="carla@gmail.com", name="Carla Dias")
    users.login_with_google(db, identity)
    monkeypatch.setattr(users, "_find_or_link_google", lambda session, ident: None)

    with pytest.raises(IntegrityError):
        users.login_with_google(db, identity)


def test_database_requires_a_login_method(db: Session) -> None:
    db.add(User(email="sem-login@example.com", full_name="Sem Login"))

    with pytest.raises(IntegrityError, match="ck_users_login_method"):
        db.flush()


def test_database_rejects_duplicate_google_sub(db: Session) -> None:
    db.add(User(email="a@example.com", full_name="A", google_sub="google-123"))
    db.flush()
    db.add(User(email="b@example.com", full_name="B", google_sub="google-123"))

    with pytest.raises(IntegrityError, match="uq_users_google_sub"):
        db.flush()


def test_tokens_valid_after_boundary_is_by_second(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    """Token emitido no mesmo segundo da troca de credencial continua valendo."""
    user = make_user()
    user.tokens_valid_after = datetime.now(UTC).replace(microsecond=999_999)
    db.commit()
    same_second = jwt.encode(
        {
            "sub": str(user.id),
            "type": "access",
            "iat": int(user.tokens_valid_after.timestamp()),
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        get_settings().secret_key,
        algorithm=get_settings().jwt_algorithm,
    )

    assert me(client, same_second).status_code == 200
