import os
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

import app.models  # registra os models no metadata
from app.core.security import create_access_token
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.user import User
from app.schemas.user import UserCreate
from app.services import users, workspaces

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://fintrack:fintrack@localhost:5434/fintrack_test",
)


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    engine = create_engine(TEST_DATABASE_URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    """Sessão dentro de uma transação que é desfeita no fim de cada teste."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


DEFAULT_PASSWORD = "senha-forte-123"


def workspace_of(db: Session, user: User) -> int:
    """Id do workspace pessoal (padrão) do usuário."""
    return workspaces.default_workspace_id(db, user.id)


@pytest.fixture
def make_user(db: Session) -> Callable[..., User]:
    def _make_user(
        email: str = "ana@example.com",
        password: str = DEFAULT_PASSWORD,
        full_name: str = "Ana Souza",
    ) -> User:
        return users.create_user(
            db, UserCreate(email=email, password=password, full_name=full_name)
        )

    return _make_user


@pytest.fixture
def auth_headers(make_user: Callable[..., User]) -> dict[str, str]:
    user = make_user()
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


@pytest.fixture
def other_headers(make_user: Callable[..., User]) -> dict[str, str]:
    """Token de um segundo usuário, para testar isolamento de dados."""
    user = make_user(email="bruno@example.com", full_name="Bruno Costa")
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


@pytest.fixture
def account_id(client: TestClient, auth_headers: dict[str, str]) -> int:
    response = client.post(
        "/accounts", json={"name": "Nubank", "type": "checking"}, headers=auth_headers
    )
    assert response.status_code == 201
    return int(response.json()["id"])


@pytest.fixture
def category_ids(client: TestClient, auth_headers: dict[str, str]) -> dict[str, int]:
    """Categorias padrão do usuário principal, por nome."""
    return {c["name"]: c["id"] for c in client.get("/categories", headers=auth_headers).json()}
