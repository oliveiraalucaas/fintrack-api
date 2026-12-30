"""Painel personalizável: quadros e números escolhidos, ordem, salvar e restaurar."""

from collections.abc import Callable
from typing import Any

import httpx
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, ROUTES, FakeApi, echarts
from tests.test_app import open_page, run

PERSON = {"id": 2, "email": "ana@example.com", "full_name": "Ana Souza"}
CARD_ROUTES = {
    "/reports/by-category": "categories",
    "/budgets/status": "budgets",
    "/reports/top-expenses": "top_expenses",
}


def painel(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest], demo: bool = False
) -> AppTest:
    app = logged_in(AppTest.from_file(APP))
    if not demo:
        app.session_state["user"] = PERSON
        fake_api.routes[("GET", "/users/me")] = PERSON
    app = run(app)
    fake_api.calls.clear()  # a primeira tela (Hoje) também chama as metas
    return open_page(app, "Painel")


def cards_drawn(fake_api: FakeApi) -> list[str]:
    """Os quadros desenhados, na ordem, pelas rotas que cada um chama."""
    return [CARD_ROUTES[c[1]] for c in fake_api.calls if c[0] == "GET" and c[1] in CARD_ROUTES]


def metric_labels(app: AppTest) -> list[str]:
    return [m.label for m in app.metric]


def button(app: AppTest, label: str) -> Any:
    return next(b for b in app.button if b.label == label)


def customize(app: AppTest) -> AppTest:
    return run(button(app, "Personalizar").click())


def test_default_layout_draws_everything(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = painel(fake_api, logged_in)
    assert metric_labels(app) == ["Receitas", "Despesas", "Saldo", "Taxa de poupança"]
    assert cards_drawn(fake_api) == ["categories", "budgets", "top_expenses"]
    assert ("GET", "/users/me/dashboard") in [c[:2] for c in fake_api.calls]


def test_saved_layout_hides_and_reorders(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/users/me/dashboard")] = {
        "cards": ["top_expenses", "categories"],
        "metrics": ["net", "income"],
        "customized": True,
    }
    app = painel(fake_api, logged_in)
    assert metric_labels(app) == ["Saldo", "Receitas"]
    assert cards_drawn(fake_api) == ["top_expenses", "categories"]


def test_unknown_items_from_the_api_are_ignored(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/users/me/dashboard")] = {
        "cards": ["futuro", "budgets"],
        "metrics": ["futuro"],
        "customized": True,
    }
    app = painel(fake_api, logged_in)
    assert metric_labels(app) == ["Receitas", "Despesas", "Saldo", "Taxa de poupança"]
    assert cards_drawn(fake_api) == ["budgets"]


def test_layout_error_falls_back_to_default(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/users/me/dashboard")] = httpx.Response(500, json={"detail": "x"})
    app = painel(fake_api, logged_in)
    assert len(app.metric) == 4
    assert not app.error


def test_no_cards_shows_a_hint(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/users/me/dashboard")] = {
        "cards": [],
        "metrics": ["net"],
        "customized": True,
    }
    app = painel(fake_api, logged_in)
    assert cards_drawn(fake_api) == []
    assert any("Nenhum quadro escolhido" in c.value for c in app.caption)


def test_customize_saves_choices_and_order(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    saved: dict[str, Any] = {}

    def put(**kwargs: Any) -> dict[str, Any]:
        saved.update(kwargs["json"])
        return {**kwargs["json"], "customized": True}

    fake_api.routes[("PUT", "/users/me/dashboard")] = put
    app = customize(painel(fake_api, logged_in))

    next(p for p in app.button_group if p.label.startswith("Números do topo")).set_value(
        ["income", "net"]
    )
    app.checkbox(key="dash-show-monthly").uncheck()
    app = run(app.button(key="dash-up-top_expenses").click())  # sobe acima de Metas
    fake_api.calls.clear()
    app = run(button(app, "Salvar").click())

    assert saved == {
        "cards": ["categories", "top_expenses", "budgets"],
        "metrics": ["income", "net"],
    }
    assert metric_labels(app) == ["Receitas", "Saldo"]
    assert cards_drawn(fake_api) == ["categories", "top_expenses", "budgets"]


def test_customize_needs_one_number(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("PUT", "/users/me/dashboard")] = lambda **_: {}
    app = customize(painel(fake_api, logged_in))
    next(p for p in app.button_group if p.label.startswith("Números do topo")).set_value([])
    app = run(button(app, "Salvar").click())
    assert any("pelo menos um número" in e.value for e in app.error)
    assert ("PUT", "/users/me/dashboard") not in [c[:2] for c in fake_api.calls]


def test_restore_default(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/users/me/dashboard")] = {
        "cards": ["budgets"],
        "metrics": ["net"],
        "customized": True,
    }
    fake_api.routes[("DELETE", "/users/me/dashboard")] = ROUTES[("GET", "/users/me/dashboard")]
    app = customize(painel(fake_api, logged_in))
    app = run(button(app, "Restaurar padrão").click())
    assert ("DELETE", "/users/me/dashboard") in [c[:2] for c in fake_api.calls]
    assert len(app.metric) == 4


def test_save_error_stays_in_the_dialog(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("PUT", "/users/me/dashboard")] = httpx.Response(
        422, json={"detail": "inválido"}
    )
    app = customize(painel(fake_api, logged_in))
    app = run(button(app, "Salvar").click())
    assert any("Não deu para salvar o Painel" in e.value for e in app.error)


def test_demo_keeps_the_layout_only_in_the_visit(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = customize(painel(fake_api, logged_in, demo=True))
    app.checkbox(key="dash-show-budgets").uncheck()
    app = run(button(app, "Salvar").click())

    methods = {c[:2] for c in fake_api.calls}
    assert ("GET", "/users/me/dashboard") not in methods
    assert ("PUT", "/users/me/dashboard") not in methods
    assert app.session_state["dash_layout"]["cards"] == ["categories", "monthly", "top_expenses"]


def test_default_layout_does_not_fetch_my_month(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    painel(fake_api, logged_in)
    assert ("GET", "/planning/summary") not in [c[:2] for c in fake_api.calls]


def test_numbers_from_my_month(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/users/me/dashboard")] = {
        "cards": [],
        "metrics": ["month_income", "forecast", "receivable", "extra_income"],
        "customized": True,
    }
    app = painel(fake_api, logged_in)
    values = {m.label: m.value for m in app.metric}
    assert values == {
        "Renda do mês": "R$ 8.100",
        "Sobra prevista": "R$ 5.333",
        "A receber": "R$ 750",
        "Receitas extras": "R$ 900",
    }


def test_new_cards(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/users/me/dashboard")] = {
        "cards": ["accounts", "extra_income", "balance", "bills"],
        "metrics": ["net"],
        "customized": True,
    }
    app = painel(fake_api, logged_in)
    tables = [t.value for t in app.table]
    accounts, extras = tables[0], tables[1]
    assert list(accounts["Conta"]) == ["Conta Nubank"]
    assert list(extras.columns) == ["Descrição", "Valor", "Situação"]
    assert any("Total: **R$ 900,00**" in c.value for c in app.caption)
    assert [alt for *_, alt in echarts(app)] == ["Saldo mês a mês, de nov/26 a dez/26"]
    calls = [c[:2] for c in fake_api.calls]
    assert ("GET", "/accounts") in calls
    assert ("GET", "/planning/entries") in calls


def test_new_items_can_be_chosen(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    saved: dict[str, Any] = {}

    def put(**kwargs: Any) -> dict[str, Any]:
        saved.update(kwargs["json"])
        return {**kwargs["json"], "customized": True}

    fake_api.routes[("PUT", "/users/me/dashboard")] = put
    app = customize(painel(fake_api, logged_in))
    pills = next(p for p in app.button_group if p.label.startswith("Números do topo"))
    assert len(pills.options) == 8
    pills.set_value(["net", "forecast"])
    app.checkbox(key="dash-show-accounts").check()
    app = run(button(app, "Salvar").click())
    assert saved["metrics"] == ["net", "forecast"]
    assert saved["cards"][-1] == "accounts"  # os novos começam no fim da lista


def test_too_many_numbers(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("PUT", "/users/me/dashboard")] = lambda **_: {}
    app = customize(painel(fake_api, logged_in))
    pills = next(p for p in app.button_group if p.label.startswith("Números do topo"))
    pills.set_value(list(pills.options)[:7])
    app = run(button(app, "Salvar").click())
    assert any("no máximo 6" in e.value for e in app.error)
