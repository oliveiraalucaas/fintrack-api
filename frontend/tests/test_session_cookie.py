"""Login que sobrevive ao recarregar a página (o token vai para um cookie do navegador)."""

import base64
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import session_cookie
import streamlit as st
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, ROUTES, FakeApi
from tests.test_app import help_steps, open_page, run


def jwt(exp: float) -> str:
    def part(obj: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{part({'alg': 'HS256'})}.{part({'sub': '1', 'exp': exp})}.assinatura"


def cookie_writes(app: AppTest) -> list[dict[str, Any]]:
    """O que o componente do cookie recebeu nesta execução."""
    return [
        json.loads(e.proto.json)
        for e in app.get("bidi_component")
        if e.proto.component_name == "fintrack_session_cookie"
    ]


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> Callable[[str | None], None]:
    """Simula o cookie que o navegador tem ao carregar a página.

    Como no navegador, o token só é mandado uma vez por carregamento, e só na tela de login
    (no modo de leitura)."""
    cookie: dict[str, str | None] = {"token": None}
    real_sync = session_cookie.sync

    def fake_sync(token: str | None) -> str | None:
        real_sync(token)  # desenha o componente como de verdade
        if token or st.session_state.get("_cookie_erase"):
            return None
        sent, cookie["token"] = cookie["token"], None
        return sent

    def _set(token: str | None) -> None:
        cookie["token"] = token

    monkeypatch.setattr(session_cookie, "sync", fake_sync)
    return _set


def is_login_page(app: AppTest) -> bool:
    return any(b.label == "Entrar com a conta demo" for b in app.button)


def test_seconds_left_reads_the_token_expiry() -> None:
    assert session_cookie.seconds_left(jwt(1_000_3600), now=1_000_0000) == 3600
    assert session_cookie.seconds_left(jwt(100), now=200) == 0  # já venceu
    for broken in ("", "sem-pontos", "a.@@@.c", f"a.{base64.b64encode(b'[]').decode()}.c"):
        assert session_cookie.seconds_left(broken) == 0


def test_login_page_asks_the_browser_for_the_cookie(fake_api: FakeApi, saved: Any) -> None:
    app = run(AppTest.from_file(APP))

    assert is_login_page(app)
    assert [w["mode"] for w in cookie_writes(app)] == ["read"]
    assert "token" not in json.dumps(cookie_writes(app))  # nada de token na tela de login


def test_logged_in_session_saves_the_token_in_the_cookie(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest], saved: Any
) -> None:
    app = run(logged_in(AppTest.from_file(APP)))

    [write] = cookie_writes(app)
    assert (write["name"], write["mode"], write["token"]) == (
        "fintrack_session",
        "write",
        "token-falso",
    )


def test_reloading_the_page_keeps_you_logged_in(
    fake_api: FakeApi, saved: Callable[[str | None], None]
) -> None:
    saved("token-do-cookie")

    app = run(AppTest.from_file(APP))  # sessão nova, sem nada na memória

    assert app.session_state["token"] == "token-do-cookie"
    assert app.session_state["user"] == ROUTES[("GET", "/users/me")]
    assert not is_login_page(app)
    assert help_steps(app) == []  # o "Como usar" abre sozinho só no login
    checked = [c for c in fake_api.calls if c[1] == "/users/me"]
    assert checked[0][2]["headers"]["Authorization"] == "Bearer token-do-cookie"


def test_expired_cookie_shows_the_login_and_is_erased(
    fake_api: FakeApi, saved: Callable[[str | None], None]
) -> None:
    saved("token-vencido")
    fake_api.routes[("GET", "/users/me")] = httpx.Response(
        401, json={"detail": "credenciais inválidas"}
    )

    app = run(AppTest.from_file(APP))

    assert "token" not in app.session_state
    assert is_login_page(app)
    assert not app.error  # vencer não é erro: só pede o login de novo
    assert [w["mode"] for w in cookie_writes(app)] == ["erase"]


def test_logging_out_erases_the_cookie_and_does_not_come_back(
    fake_api: FakeApi, saved: Callable[[str | None], None]
) -> None:
    saved("token-do-cookie")
    app = open_page(run(AppTest.from_file(APP)), "Minha conta")

    app = run(next(b for b in app.button if b.label == "Sair").click())
    # a aba ainda vê o cookie antigo até recarregar: não pode entrar de novo com ele
    app = run(app)

    assert "token" not in app.session_state
    assert is_login_page(app)
    assert [w["mode"] for w in cookie_writes(app)] == ["erase"]


def test_logging_in_again_after_logout_saves_the_new_token(
    fake_api: FakeApi, saved: Callable[[str | None], None]
) -> None:
    saved("token-antigo")
    fake_api.routes[("POST", "/auth/login")] = {"access_token": "token-novo"}
    app = open_page(run(AppTest.from_file(APP)), "Minha conta")
    app = run(next(b for b in app.button if b.label == "Sair").click())

    app = run(next(b for b in app.button if b.label == "Entrar com a conta demo").click())

    assert app.session_state["token"] == "token-novo"
    assert [w.get("token") for w in cookie_writes(app)] == ["token-novo"]
