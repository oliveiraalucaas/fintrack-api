"""Planejamento a dois: quem lançou cada item e a renda somando o salário de cada membro."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.models.enums import WorkspaceRole
from app.models.user import User
from app.models.workspace import WorkspaceMember
from tests.conftest import workspace_of


def h(user: User, workspace_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
    if workspace_id is not None:
        headers["X-Workspace-Id"] = str(workspace_id)
    return headers


@pytest.fixture
def ana(make_user: Callable[..., User]) -> User:
    return make_user()


@pytest.fixture
def bruno(make_user: Callable[..., User]) -> User:
    return make_user(email="bruno@example.com", full_name="Bruno Costa")


@pytest.fixture
def casa(db: Session, ana: User, bruno: User) -> int:
    """Workspace pessoal da Ana, dividido com o Bruno como editor."""
    workspace_id = workspace_of(db, ana)
    db.add(WorkspaceMember(workspace_id=workspace_id, user_id=bruno.id, role=WorkspaceRole.EDITOR))
    db.commit()
    return workspace_id


def entry(client: TestClient, headers: dict[str, str], description: str) -> dict[str, object]:
    response = client.post(
        "/planning/entries",
        json={
            "kind": "expense",
            "due_date": "2026-12-10",
            "description": description,
            "expected_amount": "100.00",
        },
        headers=headers,
    )
    assert response.status_code == 201
    created: dict[str, object] = response.json()["entries"][0]
    return created


def set_salary(client: TestClient, headers: dict[str, str], amount: str, month: str) -> None:
    salary = {"amount": amount, "pay_day": 5, "effective_from": month}
    assert client.put("/planning/salary", json=salary, headers=headers).status_code == 200


def summary(client: TestClient, user: User, month: str = "2026-12") -> dict[str, Any]:
    response = client.get("/planning/summary", params={"month": month}, headers=h(user))
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def test_entries_say_who_created_them(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    mine = entry(client, h(ana), "Mercado")
    his = entry(client, h(bruno, casa), "Farmácia")

    assert (mine["created_by_id"], mine["created_by_name"]) == (ana.id, "Ana Souza")
    assert (his["created_by_id"], his["created_by_name"]) == (bruno.id, "Bruno Costa")
    listed = client.get("/planning/entries", headers=h(ana)).json()
    assert {e["description"]: e["created_by_name"] for e in listed} == {
        "Mercado": "Ana Souza",
        "Farmácia": "Bruno Costa",
    }
    expenses = summary(client, ana)["expenses"]
    assert {e["created_by_name"] for e in expenses} == {"Ana Souza", "Bruno Costa"}


def test_filter_entries_by_author(client: TestClient, ana: User, bruno: User, casa: int) -> None:
    entry(client, h(ana), "Mercado")
    entry(client, h(bruno, casa), "Farmácia")

    response = client.get("/planning/entries", params={"created_by": bruno.id}, headers=h(ana))

    assert [e["description"] for e in response.json()] == ["Farmácia"]


def test_transactions_and_imports_say_who_created_them(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    account = client.post(
        "/accounts", json={"name": "Conjunta", "type": "checking"}, headers=h(ana)
    ).json()
    created = client.post(
        "/transactions",
        json={
            "account_id": account["id"],
            "date": "2026-11-10",
            "description": "Mercado",
            "amount": "-80.00",
        },
        headers=h(bruno, casa),
    ).json()
    upload = client.post(
        "/imports",
        data={"account_id": str(account["id"])},
        files={"file": ("x.csv", b"data,descricao,valor\n10/11/2026,Padaria,-12.50\n")},
        headers=h(ana),
    ).json()

    assert created["created_by_name"] == "Bruno Costa"
    assert upload["created_by_name"] == "Ana Souza"
    by_description = {
        t["description"]: t["created_by_name"]
        for t in client.get("/transactions", headers=h(ana)).json()["items"]
    }
    # a transação que veio do extrato leva o nome de quem importou
    assert by_description == {"Mercado": "Bruno Costa", "Padaria": "Ana Souza"}
    [record] = client.get("/imports", headers=h(bruno, casa)).json()
    assert (record["created_by_id"], record["created_by_name"]) == (ana.id, "Ana Souza")


def test_author_is_cleared_when_the_person_deletes_the_account(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    his = entry(client, h(bruno, casa), "Farmácia")

    assert client.delete("/users/me", headers=h(bruno)).status_code == 204

    kept = client.get(f"/planning/entries/{his['id']}", headers=h(ana)).json()
    assert (kept["created_by_id"], kept["created_by_name"]) == (None, None)


def test_income_adds_each_member_salary(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    set_salary(client, h(ana), "5000.00", "2026-11")
    set_salary(client, h(bruno, casa), "3000.00", "2026-12")

    november, december = summary(client, ana, "2026-11"), summary(client, ana, "2026-12")

    assert november["salary"] == "5000.00"
    assert december["salary"] == "8000.00"
    assert december["total_income"] == "8000.00"
    assert december["salary_by_member"] == [
        {"user_id": ana.id, "full_name": "Ana Souza", "amount": "5000.00", "pay_day": 5},
        {"user_id": bruno.id, "full_name": "Bruno Costa", "amount": "3000.00", "pay_day": 5},
    ]
    assert november["salary_by_member"] == [
        {"user_id": ana.id, "full_name": "Ana Souza", "amount": "5000.00", "pay_day": 5}
    ]


def test_ended_salary_is_not_listed(client: TestClient, ana: User, bruno: User, casa: int) -> None:
    set_salary(client, h(ana), "5000.00", "2026-11")
    set_salary(client, h(bruno, casa), "3000.00", "2026-11")
    set_salary(client, h(bruno, casa), "0", "2026-12")  # o Bruno parou de receber

    december = summary(client, ana)

    assert december["salary"] == "5000.00"
    assert [m["full_name"] for m in december["salary_by_member"]] == ["Ana Souza"]


def test_removed_member_takes_the_salary_along(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    set_salary(client, h(ana), "5000.00", "2026-12")
    set_salary(client, h(bruno, casa), "3000.00", "2026-12")

    removed = client.delete(f"/workspaces/{casa}/members/{bruno.id}", headers=h(ana))

    assert removed.status_code == 204
    december = summary(client, ana)
    assert december["salary"] == "5000.00"
    assert len(december["salary_by_member"]) == 1
    # o salário do Bruno no workspace pessoal dele não é afetado
    set_salary(client, h(bruno), "3000.00", "2026-12")
    assert summary(client, bruno)["salary"] == "3000.00"
