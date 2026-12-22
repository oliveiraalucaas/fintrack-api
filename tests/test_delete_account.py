"""Exclusão da própria conta (DELETE /users/me) e páginas de privacidade e termos."""

from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.account import Account
from app.models.planned_entry import PlannedEntry
from app.models.rate_limit import RateLimitBucket
from app.models.salary import SalarySetting
from app.models.transaction import Transaction
from app.models.user import User
from app.services import rate_limit
from tests.conftest import DEFAULT_PASSWORD, workspace_of


def fill_account(client: TestClient, headers: dict[str, str]) -> None:
    """Uma conta com transação, lançamento do planejamento e salário."""
    account = client.post(
        "/accounts", json={"name": "Nubank", "type": "checking"}, headers=headers
    ).json()
    transaction = {
        "account_id": account["id"],
        "date": "2026-11-10",
        "description": "Mercado",
        "amount": "-10.00",
    }
    assert client.post("/transactions", json=transaction, headers=headers).status_code == 201
    entry = {
        "kind": "expense",
        "due_date": "2026-12-10",
        "description": "Aluguel",
        "expected_amount": "1800.00",
    }
    assert client.post("/planning/entries", json=entry, headers=headers).status_code == 201
    salary = {"amount": "5000", "pay_day": 5, "effective_from": "2026-12"}
    assert client.put("/planning/salary", json=salary, headers=headers).status_code == 200


def count(db: Session, model: type, workspace_id: int) -> int:
    query = select(func.count()).select_from(model).where(model.workspace_id == workspace_id)
    return int(db.scalar(query))


def test_delete_me_removes_user_and_all_data(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
) -> None:
    ana = make_user()
    bruno = make_user(email="bruno@example.com", full_name="Bruno Costa")
    ana_headers = {"Authorization": f"Bearer {create_access_token(str(ana.id))}"}
    bruno_headers = {"Authorization": f"Bearer {create_access_token(str(bruno.id))}"}
    fill_account(client, ana_headers)
    fill_account(client, bruno_headers)
    ana_id = ana.id
    ana_ws, bruno_ws = workspace_of(db, ana), workspace_of(db, bruno)

    response = client.delete("/users/me", headers=ana_headers)

    assert response.status_code == 204
    db.expire_all()
    assert db.get(User, ana_id) is None
    for model in (Account, Transaction, PlannedEntry, SalarySetting):
        assert count(db, model, ana_ws) == 0, model.__name__
        assert count(db, model, bruno_ws) == 1, model.__name__  # o outro usuário fica intacto
    # o token antigo não vale mais
    assert client.get("/users/me", headers=ana_headers).status_code == 401
    assert client.get("/users/me", headers=bruno_headers).status_code == 200


def test_delete_me_forgets_login_attempts_by_email(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    user = make_user()
    rate_limit.hit(db, rate_limit.LOGIN_PER_ACCOUNT, user.email)
    rate_limit.hit(db, rate_limit.LOGIN_PER_ACCOUNT, "outra@example.com")
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}

    assert client.delete("/users/me", headers=headers).status_code == 204

    keys = set(db.scalars(select(RateLimitBucket.key)))
    assert f"login:email:{user.email}" not in keys
    assert "login:email:outra@example.com" in keys


def test_email_can_register_again_after_delete(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    user = make_user()
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
    assert client.delete("/users/me", headers=headers).status_code == 204

    response = client.post(
        "/auth/register",
        json={"email": user.email, "full_name": "Ana Nova", "password": DEFAULT_PASSWORD},
    )

    assert response.status_code == 201, response.text


def test_demo_account_cannot_be_deleted(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    demo = make_user(email=get_settings().demo_email, full_name="Usuária Demo")
    headers = {"Authorization": f"Bearer {create_access_token(str(demo.id))}"}

    response = client.delete("/users/me", headers=headers)

    assert response.status_code == 403
    assert "demo" in response.json()["detail"]
    assert db.get(User, demo.id) is not None


def test_delete_me_requires_login(client: TestClient) -> None:
    assert client.delete("/users/me").status_code == 401


def test_privacy_page(client: TestClient) -> None:
    response = client.get("/privacidade")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert "Política de privacidade" in html
    # o que o Google e a LGPD pedem: o que é coletado, uso limitado e como excluir
    assert "identificador" in html
    assert "api-services-user-data-policy" in html
    assert "DELETE /users/me" in html
    # com workspaces, a política diz quem vê os dados e o que acontece ao sair
    assert "quem participa dele" in html
    assert "transfira a posse" in html
    assert 'href="/termos"' in html


def test_terms_page(client: TestClient) -> None:
    response = client.get("/termos")

    assert response.status_code == 200
    assert "Termos de uso" in response.text
    assert 'href="/privacidade"' in response.text


def test_legal_pages_stay_out_of_the_api_docs(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert "/privacidade" not in paths
    assert "/termos" not in paths
    assert "delete" in paths["/users/me"]
