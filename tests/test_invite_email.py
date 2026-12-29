from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.routes.notifications import get_email_sender
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.user import User
from app.services.email import Email, EmailError


class FakeSender:
    def __init__(self) -> None:
        self.sent: list[Email] = []
        self.status: int | None = None
        self.fail = False

    def send(self, email: Email) -> None:
        if self.fail:
            raise EmailError("recusado", self.status)
        self.sent.append(email)


@pytest.fixture
def sender(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSender]:
    monkeypatch.setattr(get_settings(), "email_allowlist", "")
    fake = FakeSender()
    app.dependency_overrides[get_email_sender] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_email_sender, None)


def h(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


@pytest.fixture
def ana(make_user: Callable[..., User]) -> User:
    return make_user(full_name="Ana <Souza>")


@pytest.fixture
def casa(client: TestClient, ana: User) -> int:
    return int(client.post("/workspaces", json={"name": "Casa & cia"}, headers=h(ana)).json()["id"])


def invite(client: TestClient, ana: User, casa: int, email: str = "Bia@Example.com") -> dict:
    response = client.post(
        f"/workspaces/{casa}/invites", json={"email": email, "role": "editor"}, headers=h(ana)
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_invite_goes_by_email_with_the_link(
    client: TestClient, ana: User, casa: int, sender: FakeSender
) -> None:
    created = invite(client, ana, casa)

    assert created["email_sent"] is True
    assert created["email_note"] is None
    [email] = sender.sent
    assert email.to == "bia@example.com"
    link = f"{get_settings().public_app_url}/?convite={created['token']}"
    assert link in email.text
    assert link in email.html
    assert 'convidou você para "Casa & cia"' in email.subject
    assert "editor" in email.text
    # nome e workspace vêm do usuário: escapados no HTML
    assert "Ana &lt;Souza&gt;" in email.html
    assert "Casa &amp; cia" in email.html
    assert "<Souza>" not in email.html


def test_invite_without_sender_still_works(client: TestClient, ana: User, casa: int) -> None:
    app.dependency_overrides[get_email_sender] = lambda: None
    try:
        created = invite(client, ana, casa)
    finally:
        app.dependency_overrides.pop(get_email_sender, None)

    assert created["email_sent"] is False
    assert "não está configurado" in created["email_note"]
    assert created["token"]


def test_invite_outside_the_allowlist_is_not_emailed(
    client: TestClient, ana: User, casa: int, sender: FakeSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "email_allowlist", "outra@example.com")

    created = invite(client, ana, casa)

    assert created["email_sent"] is False
    assert "modo de teste" in created["email_note"]
    assert sender.sent == []


def test_invite_on_the_allowlist_is_emailed(
    client: TestClient, ana: User, casa: int, sender: FakeSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "email_allowlist", "outra@example.com, bia@example.com")

    assert invite(client, ana, casa)["email_sent"] is True
    assert len(sender.sent) == 1


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (403, "recusou o envio para este endereço"),
        (429, "pedidos demais"),
        (None, "não deu para falar"),
        (422, "código 422"),
    ],
)
def test_provider_refusal_keeps_the_invite(
    client: TestClient,
    ana: User,
    casa: int,
    sender: FakeSender,
    status: int | None,
    reason: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sender.fail = True
    sender.status = status

    created = invite(client, ana, casa)

    assert created["email_sent"] is False
    assert reason in created["email_note"]
    assert "mande o link à mão" in created["email_note"]
    assert "convite por e-mail não saiu" in caplog.text
    pending = client.get(f"/workspaces/{casa}/invites", headers=h(ana)).json()
    assert [i["email"] for i in pending] == ["bia@example.com"]
