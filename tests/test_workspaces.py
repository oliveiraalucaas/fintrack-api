"""Workspaces: escopo dos dados, papéis e o cabeçalho X-Workspace-Id."""

import re
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.main import app
from app.models.account import Account
from app.models.enums import WorkspaceRole
from app.models.planned_entry import PlannedEntry
from app.models.statement_import import StatementImport
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from tests.conftest import workspace_of

# Rotas que não agem dentro de um workspace.
UNSCOPED_PREFIXES = (
    "/auth",
    "/users",
    "/workspaces",
    "/invites",
    "/health",
    "/admin",
    "/privacidade",
    "/termos",
)
READ_ONLY_POSTS = {"/rules/test"}


def headers_for(user: User, workspace_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
    if workspace_id is not None:
        headers["X-Workspace-Id"] = str(workspace_id)
    return headers


def add_member(db: Session, workspace_id: int, user: User, role: WorkspaceRole) -> None:
    db.add(WorkspaceMember(workspace_id=workspace_id, user_id=user.id, role=role))
    db.commit()


@pytest.fixture
def ana(make_user: Callable[..., User]) -> User:
    return make_user()


@pytest.fixture
def bruno(make_user: Callable[..., User]) -> User:
    return make_user(email="bruno@example.com", full_name="Bruno Costa")


def scoped_routes(methods: set[str]) -> list[tuple[str, str]]:
    """Rotas documentadas que agem dentro de um workspace, com ids de exemplo no caminho."""
    routes = []
    for path, operations in app.openapi()["paths"].items():
        if path.startswith(UNSCOPED_PREFIXES):
            continue
        for method in sorted(m.upper() for m in operations):
            if method in methods:
                routes.append((method, re.sub(r"\{[^}]+\}", "1", path)))
    return routes


WRITE_ROUTES = [
    r for r in scoped_routes({"POST", "PUT", "PATCH", "DELETE"}) if r[1] not in READ_ONLY_POSTS
]
READ_ROUTES = [r for r in scoped_routes({"GET"}) if not re.search(r"/1(/|$)", r[1])]


def test_signup_creates_personal_default_workspace(
    client: TestClient, db: Session, ana: User
) -> None:
    response = client.get("/workspaces", headers=headers_for(ana))

    assert response.status_code == 200
    [workspace] = response.json()
    assert workspace["name"] == "Pessoal"
    assert workspace["role"] == "owner"
    assert workspace["is_default"] is True
    assert workspace["id"] == workspace_of(db, ana)


def test_new_workspace_has_its_own_data(client: TestClient, ana: User) -> None:
    created = client.post("/workspaces", json={"name": "  Casa  "}, headers=headers_for(ana))
    assert created.status_code == 201
    casa = created.json()
    assert (casa["name"], casa["role"], casa["is_default"]) == ("Casa", "owner", False)

    in_casa = headers_for(ana, casa["id"])
    account = {"name": "Conta conjunta", "type": "checking"}
    assert client.post("/accounts", json=account, headers=in_casa).status_code == 201

    # o workspace novo nasce com as categorias e regras padrão, separadas das do pessoal
    assert client.get("/categories", headers=in_casa).json()
    assert client.get("/rules", headers=in_casa).json()
    assert [a["name"] for a in client.get("/accounts", headers=in_casa).json()] == [
        "Conta conjunta"
    ]
    assert client.get("/accounts", headers=headers_for(ana)).json() == []
    names = [w["name"] for w in client.get("/workspaces", headers=headers_for(ana)).json()]
    assert names == ["Pessoal", "Casa"]  # o padrão primeiro


def test_same_account_name_allowed_in_different_workspaces(client: TestClient, ana: User) -> None:
    casa = client.post("/workspaces", json={"name": "Casa"}, headers=headers_for(ana)).json()
    account = {"name": "Nubank", "type": "checking"}

    assert client.post("/accounts", json=account, headers=headers_for(ana)).status_code == 201
    assert (
        client.post("/accounts", json=account, headers=headers_for(ana, casa["id"])).status_code
        == 201
    )
    assert client.post("/accounts", json=account, headers=headers_for(ana)).status_code == 409


@pytest.mark.parametrize("workspace_id", ["other", "missing"])
def test_workspace_of_someone_else_is_not_found(
    client: TestClient, db: Session, ana: User, bruno: User, workspace_id: str
) -> None:
    target = workspace_of(db, bruno) if workspace_id == "other" else 999_999
    headers = headers_for(ana, target)

    for method, path in [("GET", "/accounts"), ("POST", "/accounts")]:
        response = client.request(method, path, headers=headers, json={"name": "x"})
        assert response.status_code == 404, (method, path)
        assert response.json()["detail"] == "workspace não encontrado"


def test_invalid_workspace_header_is_rejected(client: TestClient, ana: User) -> None:
    headers = {**headers_for(ana), "X-Workspace-Id": "abc"}
    assert client.get("/accounts", headers=headers).status_code == 422


def test_references_from_another_workspace_are_rejected(client: TestClient, ana: User) -> None:
    """Uma conta do workspace pessoal não pode receber transação lançada na "Casa"."""
    personal_account = client.post(
        "/accounts", json={"name": "Nubank", "type": "checking"}, headers=headers_for(ana)
    ).json()
    casa = client.post("/workspaces", json={"name": "Casa"}, headers=headers_for(ana)).json()

    response = client.post(
        "/transactions",
        json={
            "account_id": personal_account["id"],
            "date": "2026-11-10",
            "description": "Mercado",
            "amount": "-10.00",
        },
        headers=headers_for(ana, casa["id"]),
    )

    assert response.status_code == 422
    assert (
        client.get(
            f"/accounts/{personal_account['id']}", headers=headers_for(ana, casa["id"])
        ).status_code
        == 404
    )


def test_write_routes_are_listed() -> None:
    """Garante que a matriz abaixo cobre as rotas de verdade (e não uma lista vazia)."""
    paths = {path for _, path in WRITE_ROUTES}
    assert {"/accounts", "/transactions", "/planning/entries", "/planning/salary"} <= paths
    assert "/imports" in paths
    assert len(WRITE_ROUTES) >= 20
    assert ("GET", "/accounts") in READ_ROUTES
    assert ("GET", "/reports/export") in READ_ROUTES


@pytest.mark.parametrize(("method", "path"), WRITE_ROUTES)
def test_viewer_cannot_write(
    client: TestClient, db: Session, ana: User, bruno: User, method: str, path: str
) -> None:
    add_member(db, workspace_of(db, ana), bruno, WorkspaceRole.VIEWER)

    response = client.request(method, path, headers=headers_for(bruno, workspace_of(db, ana)))

    assert response.status_code == 403, response.text
    assert "viewer" in response.json()["detail"]


@pytest.mark.parametrize(("method", "path"), READ_ROUTES)
def test_viewer_can_read(
    client: TestClient, db: Session, ana: User, bruno: User, method: str, path: str
) -> None:
    add_member(db, workspace_of(db, ana), bruno, WorkspaceRole.VIEWER)

    response = client.request(method, path, headers=headers_for(bruno, workspace_of(db, ana)))

    assert response.status_code == 200, response.text


def test_viewer_can_preview_rules(client: TestClient, db: Session, ana: User, bruno: User) -> None:
    add_member(db, workspace_of(db, ana), bruno, WorkspaceRole.VIEWER)

    response = client.post(
        "/rules/test",
        json={"description": "UBER *TRIP", "amount": "-20.00"},
        headers=headers_for(bruno, workspace_of(db, ana)),
    )

    assert response.status_code == 200
    assert response.json()["matched"] is True


@pytest.mark.parametrize("role", [WorkspaceRole.EDITOR, WorkspaceRole.ADMIN])
def test_editor_and_up_share_the_same_data(
    client: TestClient, db: Session, ana: User, bruno: User, role: WorkspaceRole
) -> None:
    ana_ws = workspace_of(db, ana)
    add_member(db, ana_ws, bruno, role)
    account = client.post(
        "/accounts", json={"name": "Conjunta", "type": "checking"}, headers=headers_for(ana)
    ).json()

    response = client.post(
        "/transactions",
        json={
            "account_id": account["id"],
            "date": "2026-11-10",
            "description": "Mercado",
            "amount": "-80.00",
        },
        headers=headers_for(bruno, ana_ws),
    )

    assert response.status_code == 201
    # a Ana vê o que o Bruno lançou, e fica registrado quem lançou
    [seen] = client.get("/transactions", headers=headers_for(ana)).json()["items"]
    assert seen["id"] == response.json()["id"]
    transaction = db.get_one(Transaction, seen["id"])
    assert transaction.created_by_id == bruno.id
    assert transaction.workspace_id == ana_ws


def test_planned_entries_and_imports_record_the_author(
    client: TestClient, db: Session, ana: User, bruno: User
) -> None:
    ana_ws = workspace_of(db, ana)
    add_member(db, ana_ws, bruno, WorkspaceRole.EDITOR)
    headers = headers_for(bruno, ana_ws)
    entry = client.post(
        "/planning/entries",
        json={
            "kind": "expense",
            "due_date": "2026-12-10",
            "description": "Luz",
            "expected_amount": "150.00",
        },
        headers=headers,
    )
    account = client.post(
        "/accounts", json={"name": "Nubank", "type": "checking"}, headers=headers
    ).json()
    upload = client.post(
        "/imports",
        data={"account_id": str(account["id"])},
        files={"file": ("x.csv", b"data,descricao,valor\n10/11/2026,Padaria,-12.50\n")},
        headers=headers,
    )

    assert entry.status_code == 201 and upload.status_code == 201
    assert db.get_one(PlannedEntry, entry.json()["entries"][0]["id"]).created_by_id == bruno.id
    record = db.get_one(StatementImport, upload.json()["id"])
    assert (record.workspace_id, record.created_by_id) == (ana_ws, bruno.id)


def test_salary_is_per_member_and_income_adds_up(
    client: TestClient, db: Session, ana: User, bruno: User
) -> None:
    ana_ws = workspace_of(db, ana)
    add_member(db, ana_ws, bruno, WorkspaceRole.EDITOR)
    ana_h, bruno_h = headers_for(ana), headers_for(bruno, ana_ws)
    for headers, amount in [(ana_h, "5000.00"), (bruno_h, "3000.00")]:
        salary = {"amount": amount, "pay_day": 5, "effective_from": "2026-11"}
        assert client.put("/planning/salary", json=salary, headers=headers).status_code == 200
    # o Bruno muda o dele a partir de dezembro; o da Ana continua
    raise_ = {"amount": "3500.00", "pay_day": 5, "effective_from": "2026-12"}
    client.put("/planning/salary", json=raise_, headers=bruno_h)

    mine = client.get("/planning/salary", params={"month": "2026-12"}, headers=bruno_h).json()
    assert mine["current"]["amount"] == "3500.00"
    assert [h["amount"] for h in mine["history"]] == ["3000.00", "3500.00"]
    hers = client.get("/planning/salary", params={"month": "2026-12"}, headers=ana_h).json()
    assert [h["amount"] for h in hers["history"]] == ["5000.00"]

    def income(month: str) -> str:
        summary = client.get("/planning/summary", params={"month": month}, headers=ana_h)
        return str(summary.json()["salary"])

    assert income("2026-10") == "0.00"
    assert income("2026-11") == "8000.00"
    assert income("2026-12") == "8500.00"
    # o salário do Bruno no workspace da Ana não aparece no workspace pessoal dele
    own = client.get(
        "/planning/summary", params={"month": "2026-12"}, headers=headers_for(bruno)
    ).json()
    assert own["salary"] == "0.00"


def test_rename_needs_admin(client: TestClient, db: Session, ana: User, bruno: User) -> None:
    ana_ws = workspace_of(db, ana)
    add_member(db, ana_ws, bruno, WorkspaceRole.EDITOR)

    as_editor = client.patch(
        f"/workspaces/{ana_ws}", json={"name": "Casa"}, headers=headers_for(bruno)
    )
    assert as_editor.status_code == 403

    db.execute(
        WorkspaceMember.__table__.update()
        .where(WorkspaceMember.user_id == bruno.id, WorkspaceMember.workspace_id == ana_ws)
        .values(role=WorkspaceRole.ADMIN)
    )
    db.commit()
    as_admin = client.patch(
        f"/workspaces/{ana_ws}", json={"name": "Casa"}, headers=headers_for(bruno)
    )
    assert as_admin.status_code == 200
    assert as_admin.json()["role"] == "admin"
    assert client.get("/workspaces", headers=headers_for(ana)).json()[0]["name"] == "Casa"


def test_rename_by_non_member_is_not_found(
    client: TestClient, db: Session, ana: User, bruno: User
) -> None:
    response = client.patch(
        f"/workspaces/{workspace_of(db, ana)}", json={"name": "x"}, headers=headers_for(bruno)
    )
    assert response.status_code == 404


def test_member_sees_shared_workspace_in_list(
    client: TestClient, db: Session, ana: User, bruno: User
) -> None:
    add_member(db, workspace_of(db, ana), bruno, WorkspaceRole.VIEWER)

    listed = client.get("/workspaces", headers=headers_for(bruno)).json()

    assert [(w["id"], w["role"], w["is_default"]) for w in listed] == [
        (workspace_of(db, bruno), "owner", True),
        (workspace_of(db, ana), "viewer", False),
    ]


def test_deleting_member_keeps_shared_data(
    client: TestClient, db: Session, ana: User, bruno: User
) -> None:
    """Quem sai excluindo a conta leva só os próprios workspaces; o que lançou no
    workspace dos outros fica, sem autor."""
    ana_ws = workspace_of(db, ana)
    bruno_ws = workspace_of(db, bruno)
    add_member(db, ana_ws, bruno, WorkspaceRole.EDITOR)
    account = client.post(
        "/accounts", json={"name": "Conjunta", "type": "checking"}, headers=headers_for(ana)
    ).json()
    created = client.post(
        "/transactions",
        json={
            "account_id": account["id"],
            "date": "2026-11-10",
            "description": "Mercado",
            "amount": "-80.00",
        },
        headers=headers_for(bruno, ana_ws),
    ).json()

    assert client.delete("/users/me", headers=headers_for(bruno)).status_code == 204

    db.expire_all()
    assert db.get(Workspace, bruno_ws) is None
    assert db.get(Workspace, ana_ws) is not None
    transaction = db.get_one(Transaction, created["id"])
    assert transaction.created_by_id is None
    assert db.scalar(select(Account).where(Account.workspace_id == ana_ws)) is not None
    members = db.scalars(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ana_ws))
    assert [m.user_id for m in members] == [ana.id]


def test_database_allows_a_single_owner(db: Session, ana: User, bruno: User) -> None:
    db.add(
        WorkspaceMember(
            workspace_id=workspace_of(db, ana), user_id=bruno.id, role=WorkspaceRole.OWNER
        )
    )
    with pytest.raises(IntegrityError, match="uq_workspace_members_one_owner"):
        db.flush()


def test_database_allows_a_single_default_per_user(db: Session, bruno: User) -> None:
    other = Workspace(name="Outro")
    db.add(other)
    db.flush()
    db.add(
        WorkspaceMember(
            workspace_id=other.id, user_id=bruno.id, role=WorkspaceRole.OWNER, is_default=True
        )
    )
    with pytest.raises(IntegrityError, match="uq_workspace_members_one_default"):
        db.flush()
