"""Login com o Google na interface. O fluxo OIDC é do próprio Streamlit (st.login);
aqui se testa o que a FinTrack faz com ele: trocar o ID token pelo JWT da API."""

from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import streamlit
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, FakeApi
from tests.test_app import open_page, run

GOOGLE_BUTTON = "Entrar com o Google"
AUTH_SECRETS = {
    "redirect_uri": "http://localhost:8501/oauth2callback",
    "cookie_secret": "segredo-de-teste",
    "client_id": "fintrack-teste.apps.googleusercontent.com",
    "client_secret": "segredo-de-teste",
    "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
    "expose_tokens": "id",
}


class Calls:
    def __init__(self) -> None:
        self.login = 0
        self.logout = 0


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Troca st.user, st.login e st.logout por versões falsas e devolve o controle delas."""
    state = SimpleNamespace(user=SimpleNamespace(is_logged_in=False, tokens={}), calls=Calls())

    def fake_login(provider: str | None = None) -> None:
        state.calls.login += 1

    def fake_logout() -> None:
        state.calls.logout += 1

    monkeypatch.setattr(streamlit, "login", fake_login)
    monkeypatch.setattr(streamlit, "logout", fake_logout)
    monkeypatch.setattr(streamlit, "user", state.user)
    return state


def app_with_google() -> AppTest:
    app = AppTest.from_file(APP)
    app.secrets["auth"] = AUTH_SECRETS
    return app


def google_route(fake_api: FakeApi, *, linked: bool = False) -> None:
    fake_api.routes[("POST", "/auth/google")] = {
        "access_token": "token-google",
        "token_type": "bearer",
        "expires_in": 3600,
        "account_linked": linked,
    }


def test_no_google_button_without_auth_secrets(fake_api: FakeApi) -> None:
    app = run(AppTest.from_file(APP))

    assert GOOGLE_BUTTON not in [b.label for b in app.button]


def test_google_button_starts_streamlit_login(fake_api: FakeApi, google: Any) -> None:
    app = run(app_with_google())

    run(next(b for b in app.button if b.label == GOOGLE_BUTTON).click())

    assert google.calls.login == 1
    assert "token" not in app.session_state


def test_back_from_google_exchanges_id_token(fake_api: FakeApi, google: Any) -> None:
    google_route(fake_api)
    google.user.is_logged_in = True
    google.user.tokens = {"id": "id-token-do-google"}

    app = run(app_with_google())

    exchange = next(c for c in fake_api.calls if c[1] == "/auth/google")
    assert exchange[2]["json"] == {"id_token": "id-token-do-google"}
    assert app.session_state["token"] == "token-google"
    assert app.session_state["via_google"] is True
    assert app.header[0].value == "Hoje"  # entrou e caiu na página inicial
    assert not app.success  # conta já era do Google: nenhum aviso


def test_linked_account_shows_notice_once(fake_api: FakeApi, google: Any) -> None:
    google_route(fake_api, linked=True)
    google.user.is_logged_in = True
    google.user.tokens = {"id": "id-token-do-google"}

    app = run(app_with_google())

    assert "ligada ao Google" in app.success[0].value
    run(app)  # próximo rerun: o aviso não se repete
    assert not app.success


def test_api_refusal_shows_error_and_retry(fake_api: FakeApi, google: Any) -> None:
    fake_api.routes[("POST", "/auth/google")] = httpx.Response(
        401, json={"detail": "token do Google inválido ou expirado"}
    )
    google.user.is_logged_in = True
    google.user.tokens = {"id": "id-token-vencido"}

    app = run(app_with_google())

    assert "token" not in app.session_state
    assert "token do Google inválido ou expirado" in app.error[0].value
    run(next(b for b in app.button if b.label == "Tentar de novo com o Google").click())
    assert google.calls.logout == 1


def test_missing_id_token_explains_config(fake_api: FakeApi, google: Any) -> None:
    google.user.is_logged_in = True
    google.user.tokens = {}

    app = run(app_with_google())

    assert "expose_tokens" in app.error[0].value
    assert not any(c[1] == "/auth/google" for c in fake_api.calls)


def test_logout_after_google_clears_google_cookie(fake_api: FakeApi, google: Any) -> None:
    google_route(fake_api)
    google.user.is_logged_in = True
    google.user.tokens = {"id": "id-token-do-google"}
    app = open_page(run(app_with_google()), "Minha conta")

    run(next(b for b in app.button if b.label == "Sair").click())

    assert google.calls.logout == 1


def test_logout_after_password_login_does_not_touch_google(fake_api: FakeApi, google: Any) -> None:
    app = run(app_with_google())
    run(next(b for b in app.button if b.label == "Entrar com a conta demo").click())
    open_page(app, "Minha conta")

    run(next(b for b in app.button if b.label == "Sair").click())

    assert google.calls.logout == 0
    assert "token" not in app.session_state


PENDING = {
    "id": 7,
    "workspace_name": "Casa",
    "role": "editor",
    "invited_by_name": "Ana Souza",
    "expires_at": "2027-01-02T12:00:00Z",
}


def back_from_google(fake_api: FakeApi, google: Any) -> AppTest:
    google_route(fake_api)
    google.user.is_logged_in = True
    google.user.tokens = {"id": "id-token-do-google"}
    return run(app_with_google())


def invite_text(app: AppTest) -> list[str]:
    return [m.value for m in app.markdown if "convidou você" in m.value]


def test_invite_shows_up_after_google_without_the_link(fake_api: FakeApi, google: Any) -> None:
    # o Google volta numa sessão nova, sem o ?convite=: o convite vem pelo e-mail
    fake_api.routes[("GET", "/invites/mine")] = [PENDING]
    fake_api.routes[("POST", "/invites/7/accept")] = {
        "id": 2,
        "name": "Casa",
        "role": "editor",
        "is_default": False,
    }
    app = back_from_google(fake_api, google)

    [text] = invite_text(app)
    assert text.startswith("**Ana Souza** convidou você para o workspace **Casa** como")

    run(app.button(key="invite-ok-7").click())

    assert any(c[:2] == ("POST", "/invites/7/accept") for c in fake_api.calls)
    assert "Você entrou no workspace Casa." in [m.value for m in app.success]
    assert invite_text(app) == []
    assert len([c for c in fake_api.calls if c[1] == "/invites/mine"]) == 1  # uma vez só


def test_invite_found_by_email_can_wait(fake_api: FakeApi, google: Any) -> None:
    fake_api.routes[("GET", "/invites/mine")] = [PENDING]
    app = back_from_google(fake_api, google)

    run(app.button(key="invite-later-7").click())

    assert invite_text(app) == []
    assert not any(c[1] == "/invites/7/accept" for c in fake_api.calls)


def test_no_invite_banner_when_the_api_fails(fake_api: FakeApi, google: Any) -> None:
    fake_api.routes[("GET", "/invites/mine")] = httpx.Response(500, json={"detail": "falhou"})
    app = back_from_google(fake_api, google)

    assert invite_text(app) == []
    assert app.header[0].value == "Hoje"
