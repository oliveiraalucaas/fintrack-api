"""Aviso da fatura do cartão ligada a uma conta do mês: contaria as compras duas vezes."""

import datetime as dt
from collections.abc import Callable

from streamlit.testing.v1 import AppTest

from tests.conftest import APP, FakeApi
from tests.test_app import open_page, run
from tests.test_fix_entries import click
from tests.test_link_statement import MATCHES, matches_editor
from tests.test_workspaces_ui import CASA, as_member

WARNINGS = [
    {
        "transaction": {
            "id": 7,
            "account_id": 1,
            "date": "2026-12-10",
            "description": "Pagamento fatura",
            "amount": "-1500.00",
        },
        "entry_id": 20,
        "entry_description": "Fatura cartão",
        "card_purchases": "1500.00",
    }
]
ROUTE = ("GET", "/transactions/transfers/bill-warnings")


def page(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest], name: str) -> AppTest:
    fake_api.routes[ROUTE] = WARNINGS
    return open_page(run(logged_in(AppTest.from_file(APP))), name)


def test_month_warns_and_fixes_the_bill(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = page(fake_api, logged_in, "Meu mês")
    [warning] = [w for w in app.warning if "contando duas vezes" in str(w.proto)]
    assert "**Fatura cartão**" in warning.value
    assert "R$ 1.500,00" in warning.value
    asked = [c for c in fake_api.calls if c[:2] == ROUTE][-1]
    start, end = asked[2]["params"]["start_date"], asked[2]["params"]["end_date"]
    assert start.day == 1
    assert (end + dt.timedelta(days=1)) == (start + dt.timedelta(days=32)).replace(day=1)

    fake_api.routes[("POST", "/transactions/7/bill-as-transfer")] = {"marked": 2}
    click(app, "Corrigir: marcar como transferência")
    assert [c for c in fake_api.calls if c[:2] == ("POST", "/transactions/7/bill-as-transfer")]


def test_extrato_warns_too(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    app = page(fake_api, logged_in, "Extrato")
    assert [w for w in app.warning if "contando duas vezes" in str(w.proto)]
    assert [b for b in app.button if b.label == "Corrigir: marcar como transferência"]


def test_no_warning_when_nothing_is_wrong(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Meu mês")
    assert not [w for w in app.warning if "contando duas vezes" in str(w.proto)]


def test_reader_is_not_asked(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[ROUTE] = WARNINGS
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": "viewer", "is_default": True}]
    open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Meu mês")
    assert not [c for c in fake_api.calls if c[:2] == ROUTE]


def test_card_bill_match_starts_unchecked(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/planning/matches")] = [
        MATCHES[0],
        {**MATCHES[1], "entry_description": "Fatura cartão", "card_bill": True},
    ]
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Meu mês")
    assert list(matches_editor(app).value["Ligar"]) == [True, False]
    assert any("parece a fatura do cartão" in c.value for c in app.caption)
    assert any(b.label == "Ligar 1 conta(s)" for b in app.button)
