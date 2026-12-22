from collections.abc import Callable
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, FakeApi

PAGES = ["Painel", "Planejamento", "Transações", "Importar extrato", "Regras", "Exportar"]


def run(target: Any) -> AppTest:
    """Roda o app (ou o app depois de interagir com um widget) e falha se houver exceção."""
    app: AppTest = target.run(timeout=30)
    exceptions = app.get("exception")
    assert not exceptions, [e.value for e in exceptions]
    return app


def test_login_page_and_demo_login(fake_api: FakeApi) -> None:
    app = run(AppTest.from_file(APP))
    assert app.title[0].value == "FinTrack"

    demo = next(b for b in app.button if b.label == "Entrar com a conta demo")
    run(demo.click())

    assert app.session_state["token"] == "token-falso"
    login_call = next(c for c in fake_api.calls if c[1] == "/auth/login")
    assert login_call[2]["data"] == {"username": "demo@fintrack.dev", "password": "demo1234"}
    assert [m.value for m in app.metric] == ["R$ 7.232,97", "R$ 2.496,17", "R$ 4.736,80", "65,5%"]


def test_wrong_password_shows_error(fake_api: FakeApi) -> None:
    fake_api.routes[("POST", "/auth/login")] = httpx.Response(
        401, json={"detail": "e-mail ou senha incorretos"}
    )
    app = run(AppTest.from_file(APP))

    run(next(b for b in app.button if b.label == "Entrar com a conta demo").click())

    assert "token" not in app.session_state
    assert app.error[0].value == "e-mail ou senha incorretos"


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest], page: str
) -> None:
    app = run(logged_in(AppTest.from_file(APP)))

    run(app.sidebar.radio[0].set_value(page))

    assert app.header[0].value.startswith(page.split()[0])
    assert not app.error


def test_dashboard_shows_budget_status(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = run(logged_in(AppTest.from_file(APP)))

    texts = " ".join(str(getattr(e, "proto", "")) for e in app.get("progress"))
    assert "R$ 550,25 de R$ 500,00" in texts
    assert "estourou" in texts


def test_accepting_suggestion_creates_rule_and_recategorizes(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/rules")] = {"id": 99}
    fake_api.routes[("POST", "/transactions/recategorize")] = {"examined": 3, "updated": 3}
    app = run(logged_in(AppTest.from_file(APP)))
    run(app.sidebar.radio[0].set_value("Regras"))

    run(next(b for b in app.button if b.label == "Criar regra e recategorizar").click())

    created = next(c for c in fake_api.calls if c[:2] == ("POST", "/rules"))
    assert created[2]["json"] == {"pattern": "petz", "match_type": "word", "category_id": 1}
    assert app.success[0].value == "Regra criada; 3 transações atualizadas."


def test_expired_token_logs_out(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/accounts")] = httpx.Response(401, json={"detail": "expirado"})
    app = logged_in(AppTest.from_file(APP))

    app.run(timeout=30)

    assert "token" not in app.session_state


def test_api_errors_are_shown(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/reports/summary")] = httpx.Response(
        422, json={"detail": [{"msg": "start_date precisa ser anterior"}]}
    )
    app = run(logged_in(AppTest.from_file(APP)))

    assert app.error[0].value == "start_date precisa ser anterior"


def test_transactions_page_formats_values(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = run(logged_in(AppTest.from_file(APP)))
    run(app.sidebar.radio[0].set_value("Transações"))

    frame: Any = app.dataframe[0].value
    assert frame.iloc[0].to_dict() == {
        "Data": "05/12/2026",
        "Descrição": "SUPERMERCADO",
        "Categoria": "Mercado",
        "Origem": "regra",
        "Conta": "Conta Nubank",
        "Valor": "-R$ 100,00",
    }
