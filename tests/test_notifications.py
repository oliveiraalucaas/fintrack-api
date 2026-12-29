"""Resumo diário por e-mail e WhatsApp: preferências, montagem, envio sem repetir e Cron."""

import datetime as dt
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_now
from app.api.routes.notifications import get_email_sender, get_whatsapp_sender
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.user import User
from app.services import notifications
from app.services.email import Email, EmailError
from app.services.whatsapp import WhatsAppError, WhatsAppMessage

# 09:00 em São Paulo de 15/12/2026
NOW = dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.UTC)
CRON = {"Authorization": "Bearer segredo-da-cron"}


class FakeSender:
    def __init__(self) -> None:
        self.sent: list[Email] = []
        self.fail = False
        self.status: int | None = 403

    def send(self, email: Email) -> None:
        if self.fail:
            raise EmailError("recusado", self.status)
        self.sent.append(email)


class FakeChat:
    def __init__(self) -> None:
        self.sent: list[WhatsAppMessage] = []
        self.status: int | None = None  # None: funciona
        self.hint: str | None = None

    def send(self, message: WhatsAppMessage) -> None:
        if self.status is not None:
            raise WhatsAppError("recusado pela Meta", self.status or None, self.hint)
        self.sent.append(message)


@pytest.fixture
def sender() -> Iterator[FakeSender]:
    fake = FakeSender()
    app.dependency_overrides[get_email_sender] = lambda: fake
    app.dependency_overrides[get_now] = lambda: NOW
    # sem WhatsApp configurado, a não ser que o teste peça o `chat`
    app.dependency_overrides.setdefault(get_whatsapp_sender, lambda: None)
    yield fake
    app.dependency_overrides.pop(get_email_sender, None)
    app.dependency_overrides.pop(get_whatsapp_sender, None)
    app.dependency_overrides.pop(get_now, None)


@pytest.fixture
def chat() -> Iterator[FakeChat]:
    fake = FakeChat()
    app.dependency_overrides[get_whatsapp_sender] = lambda: fake
    app.dependency_overrides[get_now] = lambda: NOW
    yield fake
    app.dependency_overrides.pop(get_whatsapp_sender, None)


@pytest.fixture(autouse=True)
def cron_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "cron_secret", "segredo-da-cron")
    monkeypatch.setattr(get_settings(), "email_allowlist", "")


def h(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


@pytest.fixture
def ana(make_user: Callable[..., User]) -> User:
    return make_user()


def turn_on(client: TestClient, user: User, days: int = 3) -> None:
    response = client.put(
        "/users/me/notifications", json={"email_enabled": True, "days_ahead": days}, headers=h(user)
    )
    assert response.status_code == 200, response.text


def bill(client: TestClient, user: User, due: str, description: str, **extra: Any) -> int:
    body = {
        "kind": "expense",
        "due_date": due,
        "description": description,
        "expected_amount": "100.00",
        **extra,
    }
    response = client.post("/planning/entries", json=body, headers=h(user))
    assert response.status_code == 201, response.text
    return int(response.json()["entries"][0]["id"])


def over_budget(client: TestClient, user: User) -> None:
    headers = h(user)
    account = client.post("/accounts", json={"name": "Nubank", "type": "checking"}, headers=headers)
    categories = {c["name"]: c["id"] for c in client.get("/categories", headers=headers).json()}
    client.post(
        "/budgets",
        json={"category_id": categories["Lazer"], "monthly_limit": "50"},
        headers=headers,
    )
    created = client.post(
        "/transactions",
        json={
            "account_id": account.json()["id"],
            "category_id": categories["Lazer"],
            "date": "2026-12-12",
            "description": "CINEMA",
            "amount": "-80.00",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text


def cron_run(client: TestClient) -> dict[str, Any]:
    response = client.get("/cron/notifications", headers=CRON)
    assert response.status_code == 200, response.text
    return dict(response.json())


def cron(client: TestClient) -> dict[str, int]:
    """A rodada, com os números do e-mail no mesmo nível de `checked` e `not_allowed`."""
    data = cron_run(client)
    return {"checked": data["checked"], "not_allowed": data["not_allowed"], **data["email"]}


def turn_on_whatsapp(
    client: TestClient, user: User, number: str = "(11) 99999-0000", email: bool = False
) -> None:
    response = client.put(
        "/users/me/notifications",
        json={
            "email_enabled": email,
            "days_ahead": 3,
            "whatsapp_enabled": True,
            "whatsapp_number": number,
        },
        headers=h(user),
    )
    assert response.status_code == 200, response.text


# --- preferências ----------------------------------------------------------------------


def test_settings_start_off_and_can_be_changed(
    client: TestClient, ana: User, sender: FakeSender
) -> None:
    current = client.get("/users/me/notifications", headers=h(ana)).json()
    assert current == {
        "email": ana.email,
        "email_enabled": False,
        "days_ahead": 3,
        "whatsapp_enabled": False,
        "whatsapp_number": None,
        "can_receive": True,
        "sending_configured": True,
        "whatsapp_configured": False,
    }

    turn_on(client, ana, days=5)
    current = client.get("/users/me/notifications", headers=h(ana)).json()
    assert (current["email_enabled"], current["days_ahead"]) == (True, 5)


@pytest.mark.parametrize("days", [0, 8])
def test_days_ahead_is_between_one_and_seven(client: TestClient, ana: User, days: int) -> None:
    response = client.put(
        "/users/me/notifications", json={"email_enabled": True, "days_ahead": days}, headers=h(ana)
    )
    assert response.status_code == 422


def test_settings_say_when_sending_is_not_configured(client: TestClient, ana: User) -> None:
    app.dependency_overrides[get_email_sender] = lambda: None
    app.dependency_overrides[get_whatsapp_sender] = lambda: None
    try:
        current = client.get("/users/me/notifications", headers=h(ana)).json()
        assert (current["sending_configured"], current["whatsapp_configured"]) == (False, False)
    finally:
        app.dependency_overrides.pop(get_email_sender, None)
        app.dependency_overrides.pop(get_whatsapp_sender, None)


def test_demo_does_not_get_emails(
    client: TestClient, make_user: Callable[..., User], sender: FakeSender
) -> None:
    demo = make_user(email=get_settings().demo_email, full_name="Demo")
    assert client.get("/users/me/notifications", headers=h(demo)).json()["can_receive"] is False
    response = client.put(
        "/users/me/notifications", json={"email_enabled": True, "days_ahead": 3}, headers=h(demo)
    )
    assert response.status_code == 403
    assert client.post("/users/me/notifications/test", headers=h(demo)).status_code == 403


def test_allowlist_limits_who_receives(
    client: TestClient,
    ana: User,
    sender: FakeSender,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "email_allowlist", "outra@example.com")
    turn_on(client, ana)
    bill(client, ana, "2026-12-16", "Internet")

    assert client.get("/users/me/notifications", headers=h(ana)).json()["can_receive"] is False
    assert cron(client)["not_allowed"] == 1
    assert sender.sent == []
    assert client.post("/users/me/notifications/test", headers=h(ana)).status_code == 403


# --- o resumo --------------------------------------------------------------------------


def test_daily_digest_has_due_late_and_over_budget(
    client: TestClient, ana: User, sender: FakeSender
) -> None:
    turn_on(client, ana)
    bill(client, ana, "2026-12-13", "Internet")  # atrasada
    bill(client, ana, "2026-12-15", "Energia")  # hoje
    bill(client, ana, "2026-12-18", "Aluguel")  # daqui a 3 dias: entra
    bill(client, ana, "2026-12-19", "Academia")  # daqui a 4: fica de fora
    bill(client, ana, "2026-11-01", "Antiga")  # atrasada há mais de 30 dias: fica de fora
    paid = bill(client, ana, "2026-12-14", "Paga")
    client.patch(f"/planning/entries/{paid}", json={"status": "paid"}, headers=h(ana))
    bill(client, ana, "2026-12-15", "Salário", kind="income")  # entrada não é conta
    over_budget(client, ana)

    assert cron(client) == {
        "checked": 1,
        "sent": 1,
        "nothing_new": 0,
        "not_allowed": 0,
        "failed": 0,
    }

    [email] = sender.sent
    assert email.to == ana.email
    assert email.subject == "FinTrack: 1 atrasada, 2 a vencer, 1 meta estourada"
    assert "- Internet: R$ 100,00, atrasada desde 13/12" in email.text
    assert "- Energia: R$ 100,00, vence hoje" in email.text
    assert "- Aluguel: R$ 100,00, vence em 3 dias (18/12)" in email.text
    assert "- Lazer: R$ 80,00 de R$ 50,00" in email.text
    for left_out in ("Academia", "Antiga", "Paga", "Salário"):
        assert left_out not in email.text
    assert "/notifications/unsubscribe?token=" in email.headers["List-Unsubscribe"]
    assert "https://lom-fintrack-api.streamlit.app/hoje" in email.html


def test_nothing_is_sent_twice(client: TestClient, ana: User, sender: FakeSender) -> None:
    turn_on(client, ana)
    entry = bill(client, ana, "2026-12-16", "Internet")

    cron(client)
    assert cron(client)["nothing_new"] == 1  # a Cron rodou de novo no mesmo dia
    assert len(sender.sent) == 1

    # adiada, a conta volta a ser avisada
    client.patch(f"/planning/entries/{entry}", json={"due_date": "2026-12-17"}, headers=h(ana))
    assert cron(client)["sent"] == 1
    assert len(sender.sent) == 2


def test_late_is_warned_again_after_due_soon(
    client: TestClient, ana: User, sender: FakeSender
) -> None:
    turn_on(client, ana)
    bill(client, ana, "2026-12-16", "Internet")
    cron(client)

    app.dependency_overrides[get_now] = lambda: NOW + dt.timedelta(days=2)  # venceu e não pagou
    assert cron(client)["sent"] == 1
    assert "atrasada desde 16/12" in sender.sent[-1].text


def test_failed_email_is_retried(client: TestClient, ana: User, sender: FakeSender) -> None:
    turn_on(client, ana)
    bill(client, ana, "2026-12-16", "Internet")
    sender.fail = True
    assert cron(client)["failed"] == 1

    sender.fail = False
    assert cron(client)["sent"] == 1


def test_only_who_turned_on_gets_emails(
    client: TestClient, ana: User, make_user: Callable[..., User], sender: FakeSender
) -> None:
    bruno = make_user(email="bruno@example.com", full_name="Bruno")
    bill(client, ana, "2026-12-16", "Internet")
    bill(client, bruno, "2026-12-16", "Internet")
    turn_on(client, bruno)

    assert cron(client)["checked"] == 1
    assert [e.to for e in sender.sent] == ["bruno@example.com"]


def test_shared_workspace_is_named_when_there_are_several(
    client: TestClient, ana: User, make_user: Callable[..., User], sender: FakeSender
) -> None:
    bruno = make_user(email="bruno@example.com", full_name="Bruno")
    casa = client.post("/workspaces", json={"name": "Casa"}, headers=h(ana)).json()["id"]
    token = client.post(
        f"/workspaces/{casa}/invites", json={"email": bruno.email, "role": "editor"}, headers=h(ana)
    ).json()["token"]
    client.post("/invites/accept", json={"token": token}, headers=h(bruno))
    shared = {**h(ana), "X-Workspace-Id": str(casa)}
    client.post(
        "/planning/entries",
        json={
            "kind": "expense",
            "due_date": "2026-12-16",
            "description": "Condomínio",
            "expected_amount": "650.00",
        },
        headers=shared,
    )
    bill(client, bruno, "2026-12-17", "Celular")
    turn_on(client, bruno)

    cron(client)
    [email] = sender.sent
    assert "- Condomínio: R$ 650,00, vence amanhã · Casa" in email.text
    assert "- Celular: R$ 100,00, vence em 2 dias (17/12) · Pessoal" in email.text


def test_nothing_to_warn_sends_nothing(client: TestClient, ana: User, sender: FakeSender) -> None:
    turn_on(client, ana)
    assert cron(client)["nothing_new"] == 1
    assert sender.sent == []


# --- e-mail de teste -------------------------------------------------------------------


def test_test_email_shows_everything_and_does_not_count(
    client: TestClient, ana: User, sender: FakeSender
) -> None:
    bill(client, ana, "2026-12-16", "Internet")

    response = client.post("/users/me/notifications/test", headers=h(ana))
    assert response.status_code == 200
    assert response.json() == {"to": ana.email, "bills": 1, "budgets": 0}
    assert sender.sent[0].subject.startswith("[teste] FinTrack:")

    turn_on(client, ana)
    assert cron(client)["sent"] == 1  # o teste não marcou a conta como avisada


def test_test_email_without_anything_pending(
    client: TestClient, ana: User, sender: FakeSender
) -> None:
    assert client.post("/users/me/notifications/test", headers=h(ana)).status_code == 200
    assert "Nada pendente por enquanto." in sender.sent[0].text


@pytest.mark.parametrize(
    ("provider_status", "says"),
    [
        (403, "mesmo da conta Resend"),
        (429, "tente de novo em um minuto"),
        (None, "não deu para falar com o provedor"),
        (422, "código 422"),
    ],
)
def test_test_email_explains_provider_errors(
    client: TestClient,
    ana: User,
    sender: FakeSender,
    caplog: pytest.LogCaptureFixture,
    provider_status: int | None,
    says: str,
) -> None:
    sender.fail, sender.status = True, provider_status
    response = client.post("/users/me/notifications/test", headers=h(ana))
    assert response.status_code == 502
    assert says in response.json()["detail"]
    assert "recusado" in caplog.text  # o motivo do provedor fica no log


def test_test_email_needs_a_provider(client: TestClient, ana: User) -> None:
    app.dependency_overrides[get_email_sender] = lambda: None
    app.dependency_overrides[get_whatsapp_sender] = lambda: None
    try:
        assert client.post("/users/me/notifications/test", headers=h(ana)).status_code == 503
    finally:
        app.dependency_overrides.pop(get_email_sender, None)
        app.dependency_overrides.pop(get_whatsapp_sender, None)


# --- descadastro -----------------------------------------------------------------------


def test_unsubscribe_link_asks_before_turning_off(
    client: TestClient, db: Session, ana: User, sender: FakeSender
) -> None:
    turn_on(client, ana)
    token = notifications.unsubscribe_token(ana.id)

    page = client.get("/notifications/unsubscribe", params={"token": token})
    assert page.status_code == 200
    assert "Parar de receber" in page.text
    db.refresh(ana)
    assert ana.notify_email is True  # abrir o link (ou um leitor de e-mail abrir) não desliga

    done = client.post("/notifications/unsubscribe", params={"token": token})
    assert done.status_code == 200
    db.refresh(ana)
    assert ana.notify_email is False


@pytest.mark.parametrize(
    "token",
    ["lixo", create_access_token("1")],  # um token de login não serve para descadastrar
)
def test_invalid_unsubscribe_token(client: TestClient, token: str) -> None:
    assert client.get("/notifications/unsubscribe", params={"token": token}).status_code == 404
    assert client.post("/notifications/unsubscribe", params={"token": token}).status_code == 404


# --- Cron ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer errado"}, {"Authorization": "segredo-da-cron"}]
)
def test_cron_needs_the_secret(
    client: TestClient, sender: FakeSender, headers: dict[str, str]
) -> None:
    assert client.get("/cron/notifications", headers=headers).status_code == 401


def test_cron_is_closed_without_a_secret_configured(
    client: TestClient, sender: FakeSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "cron_secret", None)
    assert (
        client.get("/cron/notifications", headers={"Authorization": "Bearer None"}).status_code
        == 401
    )


def test_cron_needs_a_provider(client: TestClient) -> None:
    app.dependency_overrides[get_email_sender] = lambda: None
    app.dependency_overrides[get_whatsapp_sender] = lambda: None
    try:
        assert client.get("/cron/notifications", headers=CRON).status_code == 503
    finally:
        app.dependency_overrides.pop(get_email_sender, None)
        app.dependency_overrides.pop(get_whatsapp_sender, None)


def test_notification_routes_need_login(client: TestClient) -> None:
    assert client.get("/users/me/notifications").status_code == 401
    assert client.post("/users/me/notifications/test").status_code == 401
    assert client.post("/users/me/notifications/test/whatsapp").status_code == 401


def test_brl_format() -> None:
    from decimal import Decimal

    assert notifications.brl(Decimal("1234.5")) == "R$ 1.234,50"


# --- WhatsApp --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "saved"),
    [
        ("(11) 99999-0000", "5511999990000"),
        ("11 3333-4444", "551133334444"),
        ("+55 21 98888-7777", "5521988887777"),
        ("+1 415 555 0100", "14155550100"),
    ],
)
def test_whatsapp_number_is_saved_with_country_code(
    client: TestClient, ana: User, chat: FakeChat, typed: str, saved: str
) -> None:
    turn_on_whatsapp(client, ana, typed)
    current = client.get("/users/me/notifications", headers=h(ana)).json()
    assert current["whatsapp_number"] == saved
    assert (current["whatsapp_enabled"], current["whatsapp_configured"]) == (True, True)


@pytest.mark.parametrize(
    "body",
    [
        {"whatsapp_enabled": True},  # ligado sem número
        {"whatsapp_enabled": True, "whatsapp_number": "  "},
        {"whatsapp_enabled": True, "whatsapp_number": "9999-0000"},  # sem DDD
        {"whatsapp_enabled": False, "whatsapp_number": "123"},
    ],
)
def test_whatsapp_needs_a_valid_number(client: TestClient, ana: User, body: dict[str, Any]) -> None:
    response = client.put(
        "/users/me/notifications",
        json={"email_enabled": False, "days_ahead": 3, **body},
        headers=h(ana),
    )
    assert response.status_code == 422


def test_whatsapp_digest_is_one_line_per_template_rules(
    client: TestClient, ana: User, sender: FakeSender, chat: FakeChat
) -> None:
    turn_on_whatsapp(client, ana)
    bill(client, ana, "2026-12-13", "Internet")
    bill(client, ana, "2026-12-16", "Aluguel", expected_amount="1500.00")
    over_budget(client, ana)

    data = cron_run(client)
    assert data["whatsapp"] == {"sent": 1, "nothing_new": 0, "failed": 0}
    assert data["email"]["sent"] == 0  # o e-mail ficou desligado
    assert sender.sent == []
    [message] = chat.sent
    assert message.to == "5511999990000"
    first_name, summary = message.params
    assert first_name == ana.full_name.split()[0]
    assert summary == (
        "1 atrasada, 1 a vencer, 1 meta estourada. "
        "Internet R$ 100,00 (atrasada desde 13/12); Aluguel R$ 1.500,00 (vence amanhã); "
        "meta Lazer R$ 80,00 de R$ 50,00"
    )
    assert "\n" not in summary
    assert message.text == (
        "*FinTrack*: 1 atrasada, 1 a vencer, 1 meta estourada\n"
        "\n"
        "*Contas a pagar*\n"
        "• Internet R$ 100,00 (atrasada desde 13/12)\n"
        "• Aluguel R$ 1.500,00 (vence amanhã)\n"
        "\n"
        "*Metas estouradas neste mês*\n"
        "• Lazer R$ 80,00 de R$ 50,00\n"
        "\n"
        "Abrir o FinTrack: https://lom-fintrack-api.streamlit.app/hoje"
    )


def test_each_channel_has_its_own_record(
    client: TestClient, ana: User, sender: FakeSender, chat: FakeChat
) -> None:
    turn_on_whatsapp(client, ana, email=True)
    bill(client, ana, "2026-12-16", "Internet")

    chat.status = 400  # a Meta recusou: o e-mail sai mesmo assim
    first = cron_run(client)
    assert (first["email"]["sent"], first["whatsapp"]["failed"]) == (1, 1)

    chat.status = None  # no dia seguinte, o WhatsApp manda o que ficou faltando
    second = cron_run(client)
    assert (second["email"]["nothing_new"], second["whatsapp"]["sent"]) == (1, 1)
    assert len(sender.sent) == 1
    assert len(chat.sent) == 1


def test_whatsapp_only_runs_without_email(
    client: TestClient, ana: User, make_user: Callable[..., User], chat: FakeChat
) -> None:
    app.dependency_overrides[get_email_sender] = lambda: None
    try:
        bruno = make_user(email="bruno@example.com", full_name="Bruno")
        turn_on(client, bruno)  # só e-mail, que não está configurado: nem entra na conta
        turn_on_whatsapp(client, ana)
        bill(client, ana, "2026-12-16", "Internet")
        data = cron_run(client)
        assert (data["checked"], data["whatsapp"]["sent"]) == (1, 1)
    finally:
        app.dependency_overrides.pop(get_email_sender, None)


def test_whatsapp_respects_the_allowlist(
    client: TestClient,
    ana: User,
    chat: FakeChat,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    turn_on_whatsapp(client, ana)
    bill(client, ana, "2026-12-16", "Internet")
    monkeypatch.setattr(get_settings(), "email_allowlist", "outra@example.com")

    assert cron_run(client)["not_allowed"] == 1
    response = client.post("/users/me/notifications/test/whatsapp", headers=h(ana))
    assert response.status_code == 403
    assert chat.sent == []


def test_test_whatsapp_sends_everything(client: TestClient, ana: User, chat: FakeChat) -> None:
    turn_on_whatsapp(client, ana)
    bill(client, ana, "2026-12-16", "Internet")

    response = client.post("/users/me/notifications/test/whatsapp", headers=h(ana))
    assert response.status_code == 200, response.text
    assert response.json() == {"to": "5511999990000", "bills": 1, "budgets": 0}
    assert chat.sent[0].params[1].startswith("[teste] 1 a vencer. Internet")
    assert cron_run(client)["whatsapp"]["sent"] == 1  # o teste não conta como aviso


def test_test_whatsapp_needs_a_number_and_a_provider(
    client: TestClient, ana: User, chat: FakeChat
) -> None:
    assert client.post("/users/me/notifications/test/whatsapp", headers=h(ana)).status_code == 409
    app.dependency_overrides[get_whatsapp_sender] = lambda: None
    assert client.post("/users/me/notifications/test/whatsapp", headers=h(ana)).status_code == 503


@pytest.mark.parametrize(
    ("meta_status", "says"),
    [
        (401, "token do WhatsApp"),
        (429, "tente de novo em um minuto"),
        (0, "não deu para falar com o WhatsApp"),
        (400, "lista de destinatários"),
    ],
)
def test_test_whatsapp_explains_meta_errors(
    client: TestClient,
    ana: User,
    chat: FakeChat,
    caplog: pytest.LogCaptureFixture,
    meta_status: int,
    says: str,
) -> None:
    turn_on_whatsapp(client, ana)
    chat.status = meta_status
    response = client.post("/users/me/notifications/test/whatsapp", headers=h(ana))
    assert response.status_code == 502
    assert says in response.json()["detail"]
    assert "recusado pela Meta" in caplog.text


def test_demo_does_not_get_whatsapp(
    client: TestClient, make_user: Callable[..., User], chat: FakeChat
) -> None:
    demo = make_user(email=get_settings().demo_email, full_name="Demo")
    assert client.post("/users/me/notifications/test/whatsapp", headers=h(demo)).status_code == 403


def test_provider_hint_is_shown(client: TestClient, ana: User, chat: FakeChat) -> None:
    turn_on_whatsapp(client, ana)
    chat.status, chat.hint = 200, "o CallMeBot recusou a mensagem: confira a chave"
    response = client.post("/users/me/notifications/test/whatsapp", headers=h(ana))
    assert response.status_code == 502
    assert response.json()["detail"] == "o CallMeBot recusou a mensagem: confira a chave"
