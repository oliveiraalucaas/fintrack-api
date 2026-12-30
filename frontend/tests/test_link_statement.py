"""Ligar o extrato às contas do mês: a revisão em Meu mês, a ligação à mão no Extrato e o
aviso logo depois de importar."""

import datetime as dt
from collections.abc import Callable
from typing import Any

from formatting import transaction_changes
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, FakeApi
from tests.test_app import after_import, open_page, run
from tests.test_fix_entries import TRANSACTION, click, open_fix
from tests.test_workspaces_ui import CASA, as_member

MATCHES = [
    {
        "transaction_id": 1,
        "transaction_date": "2026-12-05",
        "transaction_description": "Pagamento de boleto - aluguel",
        "transaction_amount": "-1800.00",
        "entry_id": 10,
        "entry_kind": "expense",
        "entry_due_date": "2026-12-05",
        "entry_description": "Aluguel",
        "entry_amount": "1800.00",
        "reason": "descrição parecida",
    },
    {
        "transaction_id": 2,
        "transaction_date": "2026-12-24",
        "transaction_description": "PARCELA LOJA",
        "transaction_amount": "-416.50",
        "entry_id": 11,
        "entry_kind": "expense",
        "entry_due_date": "2026-12-25",
        "entry_description": "Notebook",
        "entry_amount": "416.50",
        "reason": "mesmo valor e data próxima",
    },
]


def matches_editor(app: AppTest) -> Any:
    return next(e for e in app.dataframe if "matches-" in str(e.proto))


def test_month_lists_what_the_statement_paid(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/planning/matches")] = MATCHES
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Meu mês")

    assert any("O extrato parece ter pago 2 conta(s)" in m.value for m in app.markdown)
    frame = matches_editor(app).value
    assert list(frame["Do extrato"]) == [
        "05/12 · Pagamento de boleto - aluguel",
        "24/12 · PARCELA LOJA",
    ]
    assert list(frame["Conta do mês"]) == ["Aluguel", "Notebook"]
    assert list(frame["Ligar"]) == [True, True]  # já vem marcado: é só confirmar

    click(app, "Ligar 2 conta(s)")

    [post] = [c for c in fake_api.calls if c[:2] == ("POST", "/planning/matches")]
    assert post[2]["json"] == {
        "pairs": [{"transaction_id": 1, "entry_id": 10}, {"transaction_id": 2, "entry_id": 11}]
    }


def test_nothing_to_link_shows_nothing(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Meu mês")

    assert not any("O extrato parece ter pago" in m.value for m in app.markdown)
    assert not [b for b in app.button if b.label.startswith("Ligar")]


def test_reader_does_not_get_the_review(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/planning/matches")] = MATCHES
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": "viewer", "is_default": True}]

    open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Meu mês")

    assert not [c for c in fake_api.calls if c[1] == "/planning/matches"]


def test_link_a_transaction_by_hand(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Extrato")
    app = open_fix(app, "tx-fix-panel", "tx-fix", 1)

    link = next(s for s in app.selectbox if s.label == "Pagou qual conta do mês?")
    # um gasto só paga despesas do mesmo mês
    assert link.options == [
        "Nenhuma (gasto avulso)",
        "Despesa · Aluguel · R$ 1.800,00",
        "Despesa · Notebook · Eu · 4/12 · R$ 416,50",
    ]
    asked = [c for c in fake_api.calls if c[1] == "/planning/entries"][-1][2]["params"]
    assert asked["month"] == "2026-12"
    link.set_value(10)
    click(app, "Salvar correção")

    [patch] = [c for c in fake_api.calls if c[:2] == ("PATCH", "/transactions/1")]
    assert patch[2]["json"] == {"planned_entry_id": 10}


def test_unlinking_is_a_change() -> None:
    form = {
        "account_id": 1,
        "date": dt.date(2026, 12, 5),
        "description": "SUPERMERCADO",
        "amount": 100.0,
        "income": False,
        "notes": "",
    }
    linked = {**TRANSACTION, "planned_entry_id": 10}
    assert transaction_changes(linked, **form, planned_entry_id=10) == {}
    assert transaction_changes(linked, **form) == {"planned_entry_id": None}


def test_import_points_to_the_review(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/transactions")] = {"items": [], "total": 0}
    fake_api.routes[("GET", "/planning/matches")] = MATCHES
    app = after_import(fake_api, logged_in)

    assert any("2 transação(ões) deste extrato parecem pagar contas" in i.value for i in app.info)
    assert any(b.label == "Revisar em Meu mês" for b in app.button)
