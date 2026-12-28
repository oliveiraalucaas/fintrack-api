"""Membros e convites: convidar, aceitar, mudar papel, remover, sair e passar a posse."""

import datetime as dt
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import WorkspaceRole
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceInvite, WorkspaceMember
from app.schemas.workspace import InviteCreate
from app.scripts.seed import seed
from app.services import rate_limit as rate_limits
from app.services import users, workspaces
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
def carla(make_user: Callable[..., User]) -> User:
    return make_user(email="carla@example.com", full_name="Carla Dias")


@pytest.fixture
def casa(client: TestClient, ana: User) -> int:
    """Workspace "Casa" da Ana, para dividir."""
    return int(client.post("/workspaces", json={"name": "Casa"}, headers=h(ana)).json()["id"])


def invite(
    client: TestClient, actor: User, workspace_id: int, email: str, role: str = "editor"
) -> dict[str, object]:
    response = client.post(
        f"/workspaces/{workspace_id}/invites",
        json={"email": email, "role": role},
        headers=h(actor),
    )
    assert response.status_code == 201, response.text
    body: dict[str, object] = response.json()
    return body


def accept(client: TestClient, user: User, token: object) -> int:
    response = client.post("/invites/accept", json={"token": token}, headers=h(user))
    return response.status_code


def join(
    client: TestClient, owner: User, workspace_id: int, user: User, role: str = "editor"
) -> None:
    created = invite(client, owner, workspace_id, user.email, role)
    assert accept(client, user, created["token"]) == 200


def role_of(db: Session, workspace_id: int, user: User) -> WorkspaceRole | None:
    db.expire_all()
    member = db.get(WorkspaceMember, (workspace_id, user.id))
    return member.role if member else None


# --- convites --------------------------------------------------------------------------


def test_invite_flow(client: TestClient, db: Session, ana: User, bruno: User, casa: int) -> None:
    created = invite(client, ana, casa, "  Bruno@Example.com ")
    assert created["email"] == "bruno@example.com"
    assert created["role"] == "editor"
    assert created["invited_by_name"] == "Ana Souza"

    preview = client.post("/invites/preview", json={"token": created["token"]}, headers=h(bruno))
    assert preview.status_code == 200
    assert preview.json()["workspace_name"] == "Casa"
    assert preview.json()["invited_by_name"] == "Ana Souza"

    accepted = client.post("/invites/accept", json={"token": created["token"]}, headers=h(bruno))
    assert accepted.status_code == 200
    assert accepted.json() == {**accepted.json(), "id": casa, "name": "Casa", "role": "editor"}
    assert accepted.json()["is_default"] is False  # o padrão dele continua o pessoal

    members = client.get(f"/workspaces/{casa}/members", headers=h(bruno)).json()
    assert [(m["full_name"], m["role"]) for m in members] == [
        ("Ana Souza", "owner"),
        ("Bruno Costa", "editor"),
    ]
    # o convite vale uma vez só
    assert accept(client, bruno, created["token"]) == 404
    assert client.get(f"/workspaces/{casa}/invites", headers=h(ana)).json() == []


def test_member_works_inside_the_shared_workspace(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno)
    account = {"name": "Conjunta", "type": "checking"}

    assert client.post("/accounts", json=account, headers=h(bruno, casa)).status_code == 201
    assert [a["name"] for a in client.get("/accounts", headers=h(ana, casa)).json()] == ["Conjunta"]


def test_token_is_stored_only_as_hash(
    db: Session, client: TestClient, ana: User, casa: int
) -> None:
    created = invite(client, ana, casa, "bruno@example.com")

    [row] = db.scalars(select(WorkspaceInvite)).all()
    assert row.token_hash != created["token"]
    assert row.token_hash == workspaces.hash_token(str(created["token"]))
    assert len(str(created["token"])) >= 40
    assert "token" not in client.get(f"/workspaces/{casa}/invites", headers=h(ana)).json()[0]


def test_invite_only_works_for_the_invited_email(
    client: TestClient, ana: User, bruno: User, carla: User, casa: int
) -> None:
    created = invite(client, ana, casa, "bruno@example.com")

    for path in ("/invites/preview", "/invites/accept"):
        response = client.post(path, json={"token": created["token"]}, headers=h(carla))
        assert response.status_code == 403, path
        assert "outro e-mail" in response.json()["detail"]
    # a tentativa da Carla não queima o convite do Bruno
    assert accept(client, bruno, created["token"]) == 200


def test_expired_invite_is_rejected_and_purged(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    created = invite(client, ana, casa, "bruno@example.com")
    row = db.scalars(select(WorkspaceInvite)).one()
    row.expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    db.commit()

    assert accept(client, bruno, created["token"]) == 404
    assert client.get(f"/workspaces/{casa}/invites", headers=h(ana)).json() == []
    assert db.scalars(select(WorkspaceInvite)).first() is None


def test_invite_lasts_seven_days(client: TestClient, ana: User, casa: int) -> None:
    before = dt.datetime.now(dt.UTC)
    created = invite(client, ana, casa, "bruno@example.com")

    expires_at = dt.datetime.fromisoformat(str(created["expires_at"]))
    assert dt.timedelta(days=7) <= expires_at - before < dt.timedelta(days=7, minutes=1)


def test_unknown_token_is_not_found(client: TestClient, bruno: User) -> None:
    response = client.post("/invites/accept", json={"token": "x" * 43}, headers=h(bruno))
    assert response.status_code == 404
    assert response.json()["detail"] == "convite inválido ou expirado"


def test_invite_needs_login(client: TestClient) -> None:
    assert client.post("/invites/accept", json={"token": "x" * 43}).status_code == 401


def test_revoked_invite_stops_working(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    created = invite(client, ana, casa, "bruno@example.com")

    revoked = client.delete(f"/workspaces/{casa}/invites/{created['id']}", headers=h(ana))

    assert revoked.status_code == 204
    assert accept(client, bruno, created["token"]) == 404
    again = client.delete(f"/workspaces/{casa}/invites/{created['id']}", headers=h(ana))
    assert again.status_code == 404


def test_new_invite_for_same_email_replaces_the_old_link(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    old = invite(client, ana, casa, "bruno@example.com", "viewer")
    new = invite(client, ana, casa, "bruno@example.com", "editor")

    assert len(client.get(f"/workspaces/{casa}/invites", headers=h(ana)).json()) == 1
    assert accept(client, bruno, old["token"]) == 404
    assert accept(client, bruno, new["token"]) == 200


def test_cannot_invite_someone_already_inside(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno)

    response = client.post(
        f"/workspaces/{casa}/invites", json={"email": "BRUNO@example.com"}, headers=h(ana)
    )

    assert response.status_code == 409


def test_pending_invites_are_limited(client: TestClient, ana: User, casa: int) -> None:
    for number in range(workspaces.MAX_PENDING_INVITES):
        invite(client, ana, casa, f"pessoa{number}@example.com")

    response = client.post(
        f"/workspaces/{casa}/invites", json={"email": "mais@example.com"}, headers=h(ana)
    )

    assert response.status_code == 409


@pytest.mark.parametrize(
    ("inviter_role", "invited_role", "status"),
    [
        ("owner", "admin", 201),
        ("owner", "viewer", 201),
        ("admin", "editor", 201),
        ("admin", "admin", 403),  # admin não cria outro admin
        ("editor", "viewer", 403),  # editor não convida
        ("viewer", "viewer", 403),
    ],
)
def test_who_can_invite_whom(
    client: TestClient,
    ana: User,
    bruno: User,
    casa: int,
    inviter_role: str,
    invited_role: str,
    status: int,
) -> None:
    inviter = ana
    if inviter_role != "owner":
        join(client, ana, casa, bruno, inviter_role)
        inviter = bruno

    response = client.post(
        f"/workspaces/{casa}/invites",
        json={"email": "nova@example.com", "role": invited_role},
        headers=h(inviter),
    )

    assert response.status_code == status, response.text


def test_nobody_is_invited_as_owner(client: TestClient, ana: User, casa: int) -> None:
    response = client.post(
        f"/workspaces/{casa}/invites",
        json={"email": "nova@example.com", "role": "owner"},
        headers=h(ana),
    )
    assert response.status_code == 422


def test_only_admins_see_and_revoke_invites(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    created = invite(client, ana, casa, "carla@example.com")
    join(client, ana, casa, bruno, "editor")

    assert client.get(f"/workspaces/{casa}/invites", headers=h(bruno)).status_code == 403
    revoke = client.delete(f"/workspaces/{casa}/invites/{created['id']}", headers=h(bruno))
    assert revoke.status_code == 403


def test_non_member_gets_not_found_everywhere(
    client: TestClient, ana: User, carla: User, casa: int
) -> None:
    for method, path in [
        ("GET", f"/workspaces/{casa}/members"),
        ("GET", f"/workspaces/{casa}/invites"),
        ("POST", f"/workspaces/{casa}/invites"),
        ("PUT", f"/workspaces/{casa}/default"),
        ("DELETE", f"/workspaces/{casa}"),
        ("DELETE", f"/workspaces/{casa}/members/{ana.id}"),
    ]:
        response = client.request(method, path, headers=h(carla), json={"email": "x@x.com"})
        assert response.status_code == 404, (method, path)


# --- papéis ----------------------------------------------------------------------------


def test_owner_promotes_and_demotes(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno, "viewer")

    promoted = client.patch(
        f"/workspaces/{casa}/members/{bruno.id}", json={"role": "admin"}, headers=h(ana)
    )

    assert promoted.status_code == 200
    assert promoted.json()["role"] == "admin"
    assert role_of(db, casa, bruno) == WorkspaceRole.ADMIN


@pytest.mark.parametrize(
    ("target_role", "new_role", "status"),
    [
        ("editor", "viewer", 200),
        ("viewer", "editor", 200),
        ("editor", "admin", 403),  # admin não promove a admin
        ("admin", "viewer", 403),  # nem mexe em outro admin
    ],
)
def test_admin_changes_only_roles_below(
    client: TestClient,
    ana: User,
    bruno: User,
    carla: User,
    casa: int,
    target_role: str,
    new_role: str,
    status: int,
) -> None:
    join(client, ana, casa, bruno, "admin")
    join(client, ana, casa, carla, target_role)

    response = client.patch(
        f"/workspaces/{casa}/members/{carla.id}", json={"role": new_role}, headers=h(bruno)
    )

    assert response.status_code == status, response.text


def test_owner_role_only_changes_by_transfer(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno, "admin")

    to_owner = client.patch(
        f"/workspaces/{casa}/members/{bruno.id}", json={"role": "owner"}, headers=h(ana)
    )
    demote_owner = client.patch(
        f"/workspaces/{casa}/members/{ana.id}", json={"role": "viewer"}, headers=h(ana)
    )

    assert to_owner.status_code == 422
    assert demote_owner.status_code == 409


def test_editor_cannot_change_roles(
    client: TestClient, ana: User, bruno: User, carla: User, casa: int
) -> None:
    join(client, ana, casa, bruno, "editor")
    join(client, ana, casa, carla, "viewer")

    response = client.patch(
        f"/workspaces/{casa}/members/{carla.id}", json={"role": "editor"}, headers=h(bruno)
    )

    assert response.status_code == 403


def test_changing_unknown_member_is_not_found(client: TestClient, ana: User, casa: int) -> None:
    response = client.patch(
        f"/workspaces/{casa}/members/999999", json={"role": "viewer"}, headers=h(ana)
    )
    assert response.status_code == 404


# --- remover e sair --------------------------------------------------------------------


def test_admin_removes_member_who_loses_access(
    client: TestClient, db: Session, ana: User, bruno: User, carla: User, casa: int
) -> None:
    join(client, ana, casa, bruno, "admin")
    join(client, ana, casa, carla, "editor")

    removed = client.delete(f"/workspaces/{casa}/members/{carla.id}", headers=h(bruno))

    assert removed.status_code == 204
    assert role_of(db, casa, carla) is None
    assert client.get("/accounts", headers=h(carla, casa)).status_code == 404


@pytest.mark.parametrize(("actor_role", "target_role"), [("editor", "viewer"), ("admin", "admin")])
def test_cannot_remove_equal_or_above(
    client: TestClient,
    ana: User,
    bruno: User,
    carla: User,
    casa: int,
    actor_role: str,
    target_role: str,
) -> None:
    join(client, ana, casa, bruno, actor_role)
    join(client, ana, casa, carla, target_role)

    response = client.delete(f"/workspaces/{casa}/members/{carla.id}", headers=h(bruno))

    assert response.status_code == 403


def test_nobody_removes_the_owner(client: TestClient, ana: User, bruno: User, casa: int) -> None:
    join(client, ana, casa, bruno, "admin")
    assert (
        client.delete(f"/workspaces/{casa}/members/{ana.id}", headers=h(bruno)).status_code == 403
    )


def test_member_can_leave(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno, "viewer")

    response = client.delete(f"/workspaces/{casa}/members/{bruno.id}", headers=h(bruno))

    assert response.status_code == 204
    assert role_of(db, casa, bruno) is None


def test_owner_cannot_leave(client: TestClient, ana: User, casa: int) -> None:
    response = client.delete(f"/workspaces/{casa}/members/{ana.id}", headers=h(ana))
    assert response.status_code == 409
    assert "transfira a posse" in response.json()["detail"]


def test_leaving_the_default_workspace_falls_back_to_own(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno)
    assert client.put(f"/workspaces/{casa}/default", headers=h(bruno)).status_code == 200
    assert client.get("/workspaces", headers=h(bruno)).json()[0]["id"] == casa

    client.delete(f"/workspaces/{casa}/members/{bruno.id}", headers=h(bruno))

    [only] = client.get("/workspaces", headers=h(bruno)).json()
    assert (only["id"], only["is_default"]) == (workspace_of(db, bruno), True)
    assert client.get("/accounts", headers=h(bruno)).status_code == 200


# --- padrão, posse e exclusão do workspace --------------------------------------------


def test_default_workspace_is_used_without_header(client: TestClient, ana: User, casa: int) -> None:
    account = {"name": "Só da Casa", "type": "checking"}
    client.post("/accounts", json=account, headers=h(ana, casa))

    response = client.put(f"/workspaces/{casa}/default", headers=h(ana))

    assert response.status_code == 200
    assert response.json()["is_default"] is True
    assert [a["name"] for a in client.get("/accounts", headers=h(ana)).json()] == ["Só da Casa"]
    defaults = [w["is_default"] for w in client.get("/workspaces", headers=h(ana)).json()]
    assert defaults == [True, False]


def test_transfer_ownership(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno, "viewer")

    response = client.post(
        f"/workspaces/{casa}/transfer", json={"user_id": bruno.id}, headers=h(ana)
    )

    assert response.status_code == 200
    assert response.json()["role"] == "admin"  # quem passou a posse fica como admin
    assert role_of(db, casa, bruno) == WorkspaceRole.OWNER
    assert role_of(db, casa, ana) == WorkspaceRole.ADMIN
    # agora a Ana pode sair, e o Bruno não
    assert (
        client.delete(f"/workspaces/{casa}/members/{bruno.id}", headers=h(bruno)).status_code == 409
    )
    assert client.delete(f"/workspaces/{casa}/members/{ana.id}", headers=h(ana)).status_code == 204


@pytest.mark.parametrize(("target", "status"), [("self", 409), ("stranger", 404)])
def test_transfer_needs_another_member(
    client: TestClient, ana: User, carla: User, casa: int, target: str, status: int
) -> None:
    user_id = ana.id if target == "self" else carla.id
    response = client.post(
        f"/workspaces/{casa}/transfer", json={"user_id": user_id}, headers=h(ana)
    )
    assert response.status_code == status


def test_only_owner_transfers_and_deletes(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno, "admin")

    transfer = client.post(
        f"/workspaces/{casa}/transfer", json={"user_id": bruno.id}, headers=h(bruno)
    )
    delete = client.delete(f"/workspaces/{casa}", headers=h(bruno))

    assert transfer.status_code == 403
    assert delete.status_code == 403


def test_delete_workspace_removes_its_data(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno)
    client.put(f"/workspaces/{casa}/default", headers=h(bruno))
    client.post("/accounts", json={"name": "Conjunta", "type": "checking"}, headers=h(ana, casa))

    response = client.delete(f"/workspaces/{casa}", headers=h(ana))

    assert response.status_code == 204
    db.expire_all()
    assert db.get(Workspace, casa) is None
    # o Bruno tinha a Casa como padrão: volta para o pessoal
    [only] = client.get("/workspaces", headers=h(bruno)).json()
    assert (only["id"], only["is_default"]) == (workspace_of(db, bruno), True)


def test_new_workspace_becomes_default_when_there_is_none(
    client: TestClient, db: Session, ana: User
) -> None:
    db.get_one(WorkspaceMember, (workspace_of(db, ana), ana.id)).is_default = False
    db.commit()

    created = client.post("/workspaces", json={"name": "Novo"}, headers=h(ana)).json()

    assert created["is_default"] is True


# --- toda conta sempre tem um workspace ------------------------------------------------


def only_workspace(client: TestClient, user: User) -> dict[str, object]:
    [only] = client.get("/workspaces", headers=h(user)).json()
    assert client.get("/accounts", headers=h(user)).status_code == 200
    return dict(only)


def test_deleting_the_only_workspace_gives_a_fresh_personal_one(
    client: TestClient, db: Session, ana: User
) -> None:
    pessoal = workspace_of(db, ana)
    client.post("/accounts", json={"name": "Antiga", "type": "checking"}, headers=h(ana))

    assert client.delete(f"/workspaces/{pessoal}", headers=h(ana)).status_code == 204

    fresh = only_workspace(client, ana)
    assert fresh["id"] != pessoal
    assert (fresh["name"], fresh["role"], fresh["is_default"]) == ("Pessoal", "owner", True)
    assert client.get("/accounts", headers=h(ana)).json() == []
    assert client.get("/categories", headers=h(ana)).json()  # já vem com as padrão


def test_leaving_the_last_workspace_gives_a_fresh_personal_one(
    client: TestClient, db: Session, ana: User, bruno: User
) -> None:
    pessoal = workspace_of(db, ana)
    join(client, ana, pessoal, bruno)
    client.post(f"/workspaces/{pessoal}/transfer", json={"user_id": bruno.id}, headers=h(ana))

    assert (
        client.delete(f"/workspaces/{pessoal}/members/{ana.id}", headers=h(ana)).status_code == 204
    )

    fresh = only_workspace(client, ana)
    assert fresh["id"] != pessoal
    assert (fresh["name"], fresh["role"], fresh["is_default"]) == ("Pessoal", "owner", True)


def test_member_removed_from_their_last_workspace_gets_a_fresh_one(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno)
    own = workspace_of(db, bruno)
    assert client.delete(f"/workspaces/{own}", headers=h(bruno)).status_code == 204
    # ainda participa da Casa: não ganha outro workspace
    assert only_workspace(client, bruno)["id"] == casa

    assert (
        client.delete(f"/workspaces/{casa}/members/{bruno.id}", headers=h(ana)).status_code == 204
    )

    fresh = only_workspace(client, bruno)
    assert fresh["id"] not in (own, casa)
    assert (fresh["name"], fresh["role"], fresh["is_default"]) == ("Pessoal", "owner", True)


def test_forced_account_deletion_keeps_members_with_a_workspace(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno)
    client.delete(f"/workspaces/{workspace_of(db, bruno)}", headers=h(bruno))

    users.delete_user(db, db.get_one(User, ana.id), force=True)

    fresh = only_workspace(client, bruno)
    assert fresh["id"] != casa
    assert (fresh["name"], fresh["is_default"]) == ("Pessoal", True)


# --- excluir a conta -------------------------------------------------------------------


def test_owner_with_members_cannot_delete_account(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno)

    blocked = client.delete("/users/me", headers=h(ana))

    assert blocked.status_code == 409
    assert "Casa" in blocked.json()["detail"]
    db.expire_all()
    assert db.get(User, ana.id) is not None

    client.delete(f"/workspaces/{casa}/members/{bruno.id}", headers=h(ana))
    assert client.delete("/users/me", headers=h(ana)).status_code == 204


def test_member_deleting_account_leaves_and_keeps_owner_data(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    join(client, ana, casa, bruno)

    assert client.delete("/users/me", headers=h(bruno)).status_code == 204

    db.expire_all()
    assert db.get(Workspace, casa) is not None
    members = client.get(f"/workspaces/{casa}/members", headers=h(ana)).json()
    assert [m["full_name"] for m in members] == ["Ana Souza"]


def test_invite_survives_inviter_deleting_account(
    client: TestClient, db: Session, ana: User, bruno: User, carla: User, casa: int
) -> None:
    """Quem convidou pode sair; o convite continua valendo, sem o nome de quem convidou."""
    join(client, ana, casa, bruno, "admin")
    created = invite(client, bruno, casa, "carla@example.com")
    assert client.delete("/users/me", headers=h(bruno)).status_code == 204

    preview = client.post("/invites/preview", json={"token": created["token"]}, headers=h(carla))

    assert preview.status_code == 200
    assert preview.json()["invited_by_name"] is None
    assert accept(client, carla, created["token"]) == 200


def test_accepting_when_already_inside_uses_up_the_invite(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    """Se a pessoa já entrou por outro caminho, o convite é gasto e a resposta é 409."""
    created = invite(client, ana, casa, "bruno@example.com")
    db.add(WorkspaceMember(workspace_id=casa, user_id=bruno.id, role=WorkspaceRole.VIEWER))
    db.commit()

    assert accept(client, bruno, created["token"]) == 409
    assert role_of(db, casa, bruno) == WorkspaceRole.VIEWER  # o papel não muda
    assert db.scalars(select(WorkspaceInvite)).first() is None


def test_invites_are_rate_limited_per_user(
    client: TestClient, ana: User, casa: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limits, "INVITE_PER_USER", rate_limits.Limit("invite:user", 2, 3600))
    for number in range(2):
        invite(client, ana, casa, f"pessoa{number}@example.com")

    response = client.post(
        f"/workspaces/{casa}/invites", json={"email": "mais@example.com"}, headers=h(ana)
    )

    assert response.status_code == 429
    assert "Retry-After" in response.headers


# --- conta demo ------------------------------------------------------------------------


@pytest.fixture
def demo(make_user: Callable[..., User]) -> User:
    return make_user(email=get_settings().demo_email, full_name="Usuária Demo")


def test_demo_account_cannot_invite(client: TestClient, db: Session, demo: User) -> None:
    response = client.post(
        f"/workspaces/{workspace_of(db, demo)}/invites",
        json={"email": "alguem@example.com"},
        headers=h(demo),
    )

    assert response.status_code == 403
    assert "demo" in response.json()["detail"]


def test_demo_account_cannot_join_workspaces(
    client: TestClient, ana: User, demo: User, casa: int
) -> None:
    created = invite(client, ana, casa, demo.email)

    for path in ("/invites/preview", "/invites/accept"):
        response = client.post(path, json={"token": created["token"]}, headers=h(demo))
        assert response.status_code == 403, path


def test_demo_reset_works_even_with_members(
    client: TestClient, db: Session, ana: User, demo: User
) -> None:
    """Se alguém tivesse entrado no workspace do demo, o deploy não pode travar."""
    db.add(
        WorkspaceMember(
            workspace_id=workspace_of(db, demo), user_id=ana.id, role=WorkspaceRole.VIEWER
        )
    )
    db.commit()

    assert "criado" in seed(db, dt.date(2026, 12, 15), reset=True)
    assert [w["name"] for w in client.get("/workspaces", headers=h(ana)).json()] == ["Pessoal"]


# (método, rota do OpenAPI): toda rota que altera workspaces precisa barrar a conta demo
DEMO_BLOCKED = {
    ("POST", "/workspaces"),
    ("PATCH", "/workspaces/{workspace_id}"),
    ("DELETE", "/workspaces/{workspace_id}"),
    ("PUT", "/workspaces/{workspace_id}/default"),
    ("POST", "/workspaces/{workspace_id}/transfer"),
    ("PATCH", "/workspaces/{workspace_id}/members/{user_id}"),
    ("DELETE", "/workspaces/{workspace_id}/members/{user_id}"),
    ("POST", "/workspaces/{workspace_id}/invites"),
    ("DELETE", "/workspaces/{workspace_id}/invites/{invite_id}"),
}


def test_every_workspace_change_is_listed_for_the_demo() -> None:
    from app.main import app

    changes = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/workspaces")
        for method in operations
        if method in {"post", "put", "patch", "delete"}
    }
    assert changes == DEMO_BLOCKED


def test_public_demo_cannot_change_workspaces(client: TestClient, db: Session) -> None:
    """Todo visitante usa a mesma conta demo: ela não pode excluir, renomear ou sair do
    workspace compartilhado para os outros. Cada pedido abaixo daria certo para uma conta
    comum (a demo é dona do Pessoal e editora da Casa)."""
    seed(db, dt.date(2026, 11, 25))
    demo = users.get_by_email(db, get_settings().demo_email)
    partner = users.get_by_email(db, "rafael.demo@example.com")
    assert demo is not None
    assert partner is not None
    pessoal, casa = (w["id"] for w in client.get("/workspaces", headers=h(demo)).json())
    # para mudar papel, passar a posse e cancelar convite, o Pessoal precisa de alguém e
    # de um convite (direto no banco: a API já não deixaria)
    db.add(WorkspaceMember(workspace_id=pessoal, user_id=partner.id, role=WorkspaceRole.VIEWER))
    db.commit()
    owner = workspaces.get_membership(db, demo.id, pessoal)
    assert owner is not None
    pending = workspaces.create_invite(
        db, owner, InviteCreate(email="alguem@example.com"), dt.datetime.now(dt.UTC)
    )
    requests = {
        ("POST", "/workspaces"): ("/workspaces", {"name": "Spam"}),
        ("PATCH", "/workspaces/{workspace_id}"): (f"/workspaces/{pessoal}", {"name": "Spam"}),
        ("DELETE", "/workspaces/{workspace_id}"): (f"/workspaces/{pessoal}", None),
        ("PUT", "/workspaces/{workspace_id}/default"): (f"/workspaces/{casa}/default", None),
        ("POST", "/workspaces/{workspace_id}/transfer"): (
            f"/workspaces/{pessoal}/transfer",
            {"user_id": partner.id},
        ),
        ("PATCH", "/workspaces/{workspace_id}/members/{user_id}"): (
            f"/workspaces/{pessoal}/members/{partner.id}",
            {"role": "editor"},
        ),
        ("DELETE", "/workspaces/{workspace_id}/members/{user_id}"): (
            f"/workspaces/{casa}/members/{demo.id}",
            None,
        ),
        ("POST", "/workspaces/{workspace_id}/invites"): (
            f"/workspaces/{pessoal}/invites",
            {"email": "alguem@example.com"},
        ),
        ("DELETE", "/workspaces/{workspace_id}/invites/{invite_id}"): (
            f"/workspaces/{pessoal}/invites/{pending.id}",
            None,
        ),
    }
    assert set(requests) == DEMO_BLOCKED

    for (method, _), (path, body) in requests.items():
        response = client.request(method, path, json=body, headers=h(demo))
        assert response.status_code == 403, (method, path, response.text)
        assert "demo" in response.json()["detail"]

    after = client.get("/workspaces", headers=h(demo)).json()
    assert [(w["name"], w["role"], w["is_default"]) for w in after] == [
        ("Pessoal", "owner", True),
        ("Casa", "editor", False),
    ]
    assert role_of(db, pessoal, partner) == WorkspaceRole.VIEWER
    # o que é dado continua liberado: a demo lança na Casa como editora
    joint = client.get("/accounts", headers=h(demo, casa)).json()[0]
    created = client.post(
        "/transactions",
        json={
            "account_id": joint["id"],
            "date": "2026-11-20",
            "description": "Padaria",
            "amount": "-18.50",
        },
        headers=h(demo, casa),
    )
    assert created.status_code == 201
    assert created.json()["created_by_name"] == "Usuária Demo"


# --- convites achados pelo e-mail (login do Google perde o link) ------------------------


def google(db: Session, user: User) -> User:
    user.google_sub = f"google-{user.id}"
    db.commit()
    return user


def test_google_account_finds_and_accepts_invite_without_the_link(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    invite(client, ana, casa, bruno.email, "viewer")
    google(db, bruno)

    mine = client.get("/invites/mine", headers=h(bruno))
    assert mine.status_code == 200
    [pending] = mine.json()
    assert pending == {**pending, "workspace_name": "Casa", "role": "viewer"}
    assert pending["invited_by_name"] == "Ana Souza"
    assert "token" not in pending and "email" not in pending

    accepted = client.post(f"/invites/{pending['id']}/accept", headers=h(bruno))
    assert accepted.status_code == 200
    assert accepted.json()["id"] == casa
    assert role_of(db, casa, bruno) == WorkspaceRole.VIEWER
    # vale uma vez só, e sai da lista
    assert client.post(f"/invites/{pending['id']}/accept", headers=h(bruno)).status_code == 404
    assert client.get("/invites/mine", headers=h(bruno)).json() == []


def test_password_account_only_accepts_with_the_link(
    client: TestClient, ana: User, bruno: User, casa: int
) -> None:
    # sem o Google o e-mail não foi confirmado: quem se cadastrou com o e-mail de outra
    # pessoa não pode achar o convite dela
    created = invite(client, ana, casa, bruno.email)
    assert client.get("/invites/mine", headers=h(bruno)).json() == []
    assert client.post(f"/invites/{created['id']}/accept", headers=h(bruno)).status_code == 403
    assert accept(client, bruno, created["token"]) == 200  # o link continua valendo


def test_invite_for_another_email_is_not_found(
    client: TestClient, db: Session, ana: User, bruno: User, carla: User, casa: int
) -> None:
    created = invite(client, ana, casa, carla.email)
    google(db, bruno)
    assert client.get("/invites/mine", headers=h(bruno)).json() == []
    assert client.post(f"/invites/{created['id']}/accept", headers=h(bruno)).status_code == 404
    assert client.post("/invites/999999/accept", headers=h(bruno)).status_code == 404


def test_expired_invite_is_not_listed(
    client: TestClient, db: Session, ana: User, bruno: User, casa: int
) -> None:
    created = invite(client, ana, casa, bruno.email)
    google(db, bruno)
    stored = db.get_one(WorkspaceInvite, created["id"])
    stored.expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
    db.commit()
    assert client.get("/invites/mine", headers=h(bruno)).json() == []
    assert client.post(f"/invites/{created['id']}/accept", headers=h(bruno)).status_code == 404


def test_pending_invites_need_login(client: TestClient) -> None:
    assert client.get("/invites/mine").status_code == 401
    assert client.post("/invites/1/accept").status_code == 401
