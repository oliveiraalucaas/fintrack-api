from collections.abc import Callable
from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.user import User
from tests.conftest import DEFAULT_PASSWORD

REGISTER_PAYLOAD = {
    "email": "Joao@Example.com",
    "full_name": "João Lima",
    "password": "segredo123",
}


def login(client: TestClient, email: str, password: str):  # type: ignore[no-untyped-def]
    return client.post("/auth/login", data={"username": email, "password": password})


# ---------- cadastro ----------


def test_register_creates_user_with_normalized_email(client: TestClient, db: Session) -> None:
    response = client.post("/auth/register", json=REGISTER_PAYLOAD)

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "joao@example.com"
    assert body["full_name"] == "João Lima"
    assert "password" not in body
    assert "hashed_password" not in body


def test_register_stores_password_hashed(client: TestClient, db: Session) -> None:
    client.post("/auth/register", json=REGISTER_PAYLOAD)

    user = db.query(User).filter_by(email="joao@example.com").one()
    assert user.hashed_password != REGISTER_PAYLOAD["password"]
    assert user.hashed_password.startswith("$argon2id$")


def test_register_rejects_duplicate_email_case_insensitive(client: TestClient) -> None:
    client.post("/auth/register", json=REGISTER_PAYLOAD)

    response = client.post("/auth/register", json={**REGISTER_PAYLOAD, "email": "JOAO@example.COM"})

    assert response.status_code == 409
    assert response.json() == {"detail": "e-mail já cadastrado"}


@pytest.mark.parametrize(
    "password",
    ["curta1", "somenteletras", "1234567890"],
    ids=["menos-de-8", "sem-numero", "sem-letra"],
)
def test_register_rejects_weak_password(client: TestClient, password: str) -> None:
    response = client.post("/auth/register", json={**REGISTER_PAYLOAD, "password": password})

    assert response.status_code == 422


def test_register_rejects_invalid_email(client: TestClient) -> None:
    response = client.post("/auth/register", json={**REGISTER_PAYLOAD, "email": "nao-e-email"})

    assert response.status_code == 422


# ---------- login ----------


def test_login_returns_bearer_token(client: TestClient, make_user: Callable[..., User]) -> None:
    user = make_user()

    response = login(client, "ANA@example.com", DEFAULT_PASSWORD)

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == get_settings().access_token_expire_minutes * 60
    payload = jwt.decode(
        body["access_token"], get_settings().secret_key, algorithms=[get_settings().jwt_algorithm]
    )
    assert payload["sub"] == str(user.id)


def test_login_wrong_password_returns_401(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    make_user()

    response = login(client, "ana@example.com", "senha-errada-1")

    assert response.status_code == 401
    assert response.json() == {"detail": "e-mail ou senha incorretos"}


def test_login_unknown_email_returns_same_401(client: TestClient) -> None:
    response = login(client, "ninguem@example.com", DEFAULT_PASSWORD)

    assert response.status_code == 401
    assert response.json() == {"detail": "e-mail ou senha incorretos"}


def test_login_inactive_user_returns_401(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    user = make_user()
    user.is_active = False
    db.commit()

    response = login(client, "ana@example.com", DEFAULT_PASSWORD)

    assert response.status_code == 401


# ---------- rota protegida ----------


def test_me_returns_current_user(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/users/me", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["email"] == "ana@example.com"


def test_full_flow_register_login_me(client: TestClient) -> None:
    client.post("/auth/register", json=REGISTER_PAYLOAD)
    token = login(client, "joao@example.com", "segredo123").json()["access_token"]

    response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["email"] == "joao@example.com"


def test_me_without_token_returns_401(client: TestClient) -> None:
    response = client.get("/users/me")

    assert response.status_code == 401


@pytest.mark.parametrize(
    "token",
    [
        "nao-e-um-jwt",
        jwt.encode({"sub": "1"}, "outra-chave-secreta-com-32-caracteres!!", algorithm="HS256"),
    ],
    ids=["lixo", "assinatura-errada"],
)
def test_me_with_invalid_token_returns_401(client: TestClient, token: str) -> None:
    response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_with_expired_token_returns_401(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    user = make_user()
    token = create_access_token(str(user.id), expires_delta=timedelta(seconds=-1))

    response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


def test_me_with_token_of_deleted_user_returns_401(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    user = make_user()
    token = create_access_token(str(user.id))
    db.delete(user)
    db.commit()

    response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


def test_me_rejects_token_without_access_type(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    user = make_user()
    settings = get_settings()
    token = jwt.encode(
        {"sub": str(user.id), "iat": 0, "exp": 9_999_999_999},
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )

    response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


# ---------- configuração ----------


def test_production_requires_real_secret_key() -> None:
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(environment="production")

    settings = Settings(environment="production", secret_key="x" * 32)
    assert settings.secret_key == "x" * 32


def test_me_with_token_of_inactive_user_returns_401(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    user = make_user()
    token = create_access_token(str(user.id))
    user.is_active = False
    db.commit()

    response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


def test_database_urls_are_normalized_to_psycopg() -> None:
    settings = Settings(
        database_url="postgres://u:p@host/db?sslmode=require",
        database_url_unpooled="postgresql://u:p@direct/db",
    )

    assert settings.database_url == "postgresql+psycopg://u:p@host/db?sslmode=require"
    assert settings.migration_database_url == "postgresql+psycopg://u:p@direct/db"
    assert Settings(database_url="sqlite:///x.db").migration_database_url == "sqlite:///x.db"


def test_root_redirects_to_docs(client: TestClient) -> None:
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/docs"
