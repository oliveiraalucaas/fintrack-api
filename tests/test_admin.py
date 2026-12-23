"""Painel da administração do sistema: só totais, e só para quem está em ADMIN_EMAILS e
entra com o Google."""

import datetime as dt
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.demo import PARTNER_EMAIL
from app.core.security import create_access_token
from app.models.enums import WorkspaceRole
from app.models.planning_import import PlanningImport
from app.models.user import User
from app.models.workspace import WorkspaceMember
from tests.conftest import workspace_of

ADMIN = "chefe@example.com"


def h(user: User, workspace_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
    if workspace_id is not None:
        headers["X-Workspace-Id"] = str(workspace_id)
    return headers


def with_google(db: Session, user: User) -> User:
    """Liga a conta ao Google, como o primeiro login com o Google faria."""
    user.google_sub = f"google-{user.id}"
    db.commit()
    return user


@pytest.fixture
def admin_emails(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    def set_list(value: str) -> None:
        monkeypatch.setattr(get_settings(), "admin_emails", value)

    set_list(f" {ADMIN.upper()} , outra@example.com")  # como alguém digitaria na Vercel
    return set_list


@pytest.fixture
def chefe(db: Session, make_user: Callable[..., User], admin_emails: object) -> User:
    return with_google(db, make_user(email=ADMIN, full_name="Chefe"))


def shared_workspace(client: TestClient, db: Session, owner: User, member: User) -> int:
    casa = client.post("/workspaces", json={"name": "Casa"}, headers=h(owner)).json()["id"]
    db.add(WorkspaceMember(workspace_id=casa, user_id=member.id, role=WorkspaceRole.EDITOR))
    db.commit()
    return int(casa)


def planned(client: TestClient, headers: dict[str, str], description: str) -> None:
    entry = {"kind": "expense", "due_date": "2026-12-10", "description": description}
    response = client.post(
        "/planning/entries", json={**entry, "expected_amount": "10.00"}, headers=headers
    )
    assert response.status_code == 201, response.text


def stats(client: TestClient, user: User) -> dict[str, int]:
    response = client.get("/admin/stats", headers=h(user))
    assert response.status_code == 200, response.text
    return dict(response.json())


def test_admin_sees_the_system_totals_without_the_demo(
    client: TestClient, db: Session, make_user: Callable[..., User], chefe: User
) -> None:
    ana = make_user()
    bruno = make_user(email="bruno@example.com", full_name="Bruno Costa")
    casa = shared_workspace(client, db, ana, bruno)
    planned(client, h(ana), "Aluguel")
    planned(client, h(ana), "Internet")
    planned(client, h(bruno, casa), "Mercado")
    account = client.post(
        "/accounts", json={"name": "Conjunta", "type": "checking"}, headers=h(ana)
    ).json()["id"]
    sale = {"account_id": account, "date": "2026-12-10", "description": "Venda", "amount": "50"}
    assert client.post("/transactions", json=sale, headers=h(ana)).status_code == 201
    statement = client.post(
        "/imports",
        data={"account_id": str(account)},
        files={"file": ("x.csv", b"data,descricao,valor\n10/12/2026,Padaria,-12.50\n")},
        headers=h(ana),
    )
    assert statement.status_code == 201, statement.text
    db.add(PlanningImport(workspace_id=casa, created_by_id=bruno.id, entry_count=1))
    # a demo pública: as duas contas, os workspaces delas e o que há neles não contam
    demo = make_user(email=get_settings().demo_email, full_name="Usuária Demo")
    partner = make_user(email=PARTNER_EMAIL, full_name="Rafael Demo")
    demo_casa = shared_workspace(client, db, partner, demo)
    planned(client, h(demo), "Academia")
    planned(client, h(demo, demo_casa), "Feira")
    db.add(PlanningImport(workspace_id=demo_casa, created_by_id=demo.id, entry_count=1))
    # uma conta antiga: conta no total, mas não entre as novas
    bruno.created_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=31)
    db.commit()

    assert stats(client, chefe) == {
        "users": 3,  # chefe, Ana e Bruno
        "new_users_30d": 2,
        "workspaces": 4,  # o Pessoal de cada um e a Casa
        "shared_workspaces": 1,
        "planned_entries": 3,
        "transactions": 2,  # a lançada à mão e a do extrato
        "planning_imports": 1,
        "statement_imports": 1,
    }
    assert workspace_of(db, demo) != workspace_of(db, ana)


def test_only_the_admin_sees_the_totals(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    admin_emails: Callable[[str], None],
) -> None:
    chefe = make_user(email=ADMIN, full_name="Chefe")
    other = with_google(db, make_user())

    # o cadastro com senha não confirma o e-mail: sem o Google, não vale
    assert client.get("/admin/stats", headers=h(chefe)).status_code == 403
    assert client.get("/users/me", headers=h(chefe)).json()["is_admin"] is False
    with_google(db, chefe)
    assert client.get("/admin/stats", headers=h(chefe)).status_code == 200
    assert client.get("/users/me", headers=h(chefe)).json()["is_admin"] is True
    # fora da lista, mesmo com o Google
    denied = client.get("/admin/stats", headers=h(other))
    assert (denied.status_code, denied.json()["detail"]) == (
        403,
        "acesso restrito à administração do sistema",
    )
    assert client.get("/users/me", headers=h(other)).json()["is_admin"] is False
    assert client.get("/admin/stats").status_code == 401
    admin_emails("")  # sem ADMIN_EMAILS, ninguém administra
    assert client.get("/admin/stats", headers=h(chefe)).status_code == 403


def test_demo_is_never_admin(
    client: TestClient,
    db: Session,
    make_user: Callable[..., User],
    admin_emails: Callable[[str], None],
) -> None:
    """A demo é pública: se ela administrasse, qualquer visitante veria os totais."""
    demo = with_google(db, make_user(email=get_settings().demo_email))
    admin_emails(get_settings().demo_email)

    assert client.get("/admin/stats", headers=h(demo)).status_code == 403
    assert client.get("/users/me", headers=h(demo)).json()["is_admin"] is False


def test_admin_emails_come_from_a_comma_separated_list() -> None:
    listed = Settings(admin_emails=" Chefe@Example.com, ,outra@example.com ")

    assert listed.admin_email_set == frozenset({"chefe@example.com", "outra@example.com"})
    assert Settings(admin_emails="").admin_email_set == frozenset()
