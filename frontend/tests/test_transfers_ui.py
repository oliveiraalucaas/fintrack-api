"""Transferência entre as contas: o quadro de pares no Extrato, a marcação à mão e o aviso
depois de importar."""

import datetime as dt
from collections.abc import Callable
from typing import Any

from formatting import transaction_changes
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, ROUTES, FakeApi
from tests.test_app import after_import, open_page, run
from tests.test_fix_entries import TRANSACTION, click, open_fix
from tests.test_workspaces_ui import CASA, as_member

PAIRS = [
    {
        "outgoing": {
            "id": 1,
            "account_id": 1,
            "date": "2026-12-10",
            "description": "Pagamento fatura",
            "amount": "-1500.00",
        },
        "incoming": {
            "id": 2,
            "account_id": 2,
            "date": "2026-12-12",
            "description": "Pagamento recebido",
            "amount": "1500.00",
        },
        "days_apart": 2,
    }
]
ACCOUNTS = [
    {"id": 1, "name": "Conta corrente", "type": "checking", "balance": "10.00"},
    {"id": 2, "name": "Cartão", "type": "credit_card", "balance": "0.00"},
]


def extrato(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> AppTest:
    fake_api.routes[("GET", "/accounts")] = ACCOUNTS
    return open_page(run(logged_in(AppTest.from_file(APP))), "Extrato")


def transfers_editor(app: AppTest) -> Any:
    return next(e for e in app.dataframe if "transfers-" in str(e.proto))


def test_extrato_lists_the_pairs(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/transactions/transfers/suggestions")] = PAIRS
    app = extrato(fake_api, logged_in)

    assert any("1 par(es) parecem dinheiro entre as suas contas" in m.value for m in app.markdown)
    frame = transfers_editor(app).value
    assert list(frame["Saiu de"]) == ["Conta corrente · 10/12 · Pagamento fatura"]
    assert list(frame["Entrou em"]) == ["Cartão · 12/12 · Pagamento recebido"]
    assert list(frame["Marcar"]) == [True]
    assert list(frame["Valor"]) == ["R$ 1.500,00"]
    asked = [c for c in fake_api.calls if c[1] == "/transactions/transfers/suggestions"][-1]
    assert asked[2]["params"]["start_date"] <= asked[2]["params"]["end_date"]

    fake_api.routes[("POST", "/transactions/transfers")] = {"marked": 2}
    click(app, "Marcar 1 como transferência")

    [post] = [c for c in fake_api.calls if c[:2] == ("POST", "/transactions/transfers")]
    assert post[2]["json"] == {"pairs": [{"outgoing_id": 1, "incoming_id": 2}]}


def test_no_pairs_shows_nothing(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    app = extrato(fake_api, logged_in)
    assert not any("parecem dinheiro" in m.value for m in app.markdown)
    assert not [b for b in app.button if "como transferência" in b.label]


def test_reader_does_not_get_the_pairs(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/transactions/transfers/suggestions")] = PAIRS
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": "viewer", "is_default": True}]
    open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Extrato")
    assert not [c for c in fake_api.calls if c[1] == "/transactions/transfers/suggestions"]


def test_list_shows_which_are_transfers(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    [item] = ROUTES[("GET", "/transactions")]["items"]
    fake_api.routes[("GET", "/transactions")] = {
        "items": [{**item, "is_transfer": True}, {**item, "id": 3, "is_transfer": False}],
        "total": 2,
    }
    app = extrato(fake_api, logged_in)
    frame = next(e for e in app.dataframe if "tx-editor-" in str(e.proto)).value
    assert list(frame["Transferência"]) == ["Sim", ""]


def test_mark_one_transaction_by_hand(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_fix(extrato(fake_api, logged_in), "tx-fix-panel", "tx-fix", 1)
    next(c for c in app.checkbox if c.label == "Transferência entre as minhas contas").check()
    click(app, "Salvar correção")

    [patch] = [c for c in fake_api.calls if c[:2] == ("PATCH", "/transactions/1")]
    assert patch[2]["json"] == {"is_transfer": True}


def test_transfer_cannot_pay_a_bill(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_fix(extrato(fake_api, logged_in), "tx-fix-panel", "tx-fix", 1)
    next(c for c in app.checkbox if c.label == "Transferência entre as minhas contas").check()
    next(s for s in app.selectbox if s.label == "Pagou qual conta do mês?").set_value(10)
    app = click(app, "Salvar correção")

    assert any("não paga uma conta do mês" in e.value for e in app.error)
    assert not [c for c in fake_api.calls if c[0] == "PATCH"]


def test_transfer_flag_is_a_change() -> None:
    form = {
        "account_id": 1,
        "date": dt.date(2026, 12, 5),
        "description": "SUPERMERCADO",
        "amount": 100.0,
        "income": False,
        "notes": "",
    }
    assert transaction_changes(TRANSACTION, **form, is_transfer=False) == {}
    assert transaction_changes(TRANSACTION, **form, is_transfer=True) == {"is_transfer": True}
    marked = {**TRANSACTION, "is_transfer": True}
    assert transaction_changes(marked, **form, is_transfer=False) == {"is_transfer": False}
    assert transaction_changes(marked, **form) == {}


def test_import_points_to_the_transfers(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/transactions")] = {"items": [], "total": 0}
    fake_api.routes[("GET", "/transactions/transfers/suggestions")] = PAIRS
    app = after_import(fake_api, logged_in)
    assert any("1 par(es) parecem dinheiro entre as suas contas" in i.value for i in app.info)
