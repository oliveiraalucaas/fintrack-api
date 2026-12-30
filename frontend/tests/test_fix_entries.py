"""Corrigir e excluir o que foi lançado errado: no Planejamento e nas Transações."""

import datetime as dt
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from formatting import entry_changes, transaction_changes
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, ROUTES, FakeApi
from tests.test_app import open_page, run
from tests.test_workspaces_ui import CASA, as_member

ENTRIES = {e["id"]: e for e in ROUTES[("GET", "/planning/entries")]}
TRANSACTION = ROUTES[("GET", "/transactions")]["items"][0]


def requests(fake_api: FakeApi, method: str, path: str) -> list[dict[str, Any]]:
    return [c[2] for c in fake_api.calls if c[0] == method and c[1] == path]


def open_fix(app: AppTest, panel: str, choice_key: str, entry_id: int) -> AppTest:
    app.session_state[panel] = True  # o painel só monta o formulário aberto
    app = run(app)
    app = run(app.selectbox(key=choice_key).set_value(entry_id))
    return app


@pytest.fixture
def planning(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> AppTest:
    fake_api.routes[("PATCH", "/planning/entries/11")] = {}
    fake_api.routes[("PATCH", "/planning/entries/10")] = {}
    fake_api.routes[("PATCH", "/planning/entries/20")] = {}
    for entry_id in (11, 15):
        fake_api.routes[("DELETE", f"/planning/entries/{entry_id}")] = httpx.Response(204)
    return open_page(run(logged_in(AppTest.from_file(APP))), "Planejamento")


def text(app: AppTest, label: str) -> Any:
    return next(t for t in app.text_input if t.label.startswith(label))


def number(app: AppTest, label: str) -> Any:
    return next(n for n in app.number_input if n.label.startswith(label))


def click(app: AppTest, label: str) -> AppTest:
    return run(next(b for b in app.button if b.label == label).click())


# --- regras do que vai no PATCH -------------------------------------------------------------


def fields(entry: dict[str, Any], **override: Any) -> dict[str, Any]:
    """O formulário como ele abre: os valores atuais do lançamento."""
    base = {
        "description": entry["description"],
        "due_date": dt.date.fromisoformat(entry["due_date"]),
        "expected": float(entry["expected_amount"]),
        "actual": float(entry["actual_amount"]) if entry["actual_amount"] else None,
        "person": entry["person"] or "",
        "category_id": entry["category_id"],
        "status": entry["status"],
        "notes": entry["notes"] or "",
    }
    return base | override


def test_unchanged_form_sends_nothing() -> None:
    for entry in ENTRIES.values():
        assert entry_changes(entry, **fields(entry)) == {}


def test_only_the_changed_fields_go() -> None:
    notebook = ENTRIES[11]

    changes = entry_changes(
        notebook,
        **fields(notebook, description=" Notebook novo ", expected=420.0, person="", notes="nf"),
    )

    assert changes == {
        "description": "Notebook novo",
        "expected_amount": "420.00",
        "person": None,  # vazio apaga
        "notes": "nf",
    }


def test_empty_actual_with_pending_undoes_the_payment() -> None:
    rent = ENTRIES[10]  # pago, com valor real

    assert entry_changes(rent, **fields(rent, status="pending", actual=None)) == {
        "status": "pending",
        "actual_amount": None,
    }
    # voltar para pendente já apaga o valor real, a não ser que se digite outro
    assert entry_changes(rent, **fields(rent, status="pending")) == {
        "status": "pending",
        "actual_amount": None,
    }
    assert entry_changes(rent, **fields(rent, status="pending", actual=900.0)) == {
        "status": "pending",
        "actual_amount": "900.00",
    }
    # ainda pago: o valor real vazio não muda nada (a API não apaga sem voltar a pendente)
    assert entry_changes(rent, **fields(rent, actual=None)) == {}


def test_receivables_have_no_category() -> None:
    loan = ENTRIES[20]
    assert entry_changes(loan, **fields(loan, category_id=1)) == {}


def test_transaction_amount_keeps_the_sign_from_the_kind() -> None:
    form = {
        "account_id": 1,
        "date": dt.date(2026, 12, 5),
        "description": "SUPERMERCADO",
        "amount": 100.0,
        "income": False,
        "notes": "",
    }
    assert transaction_changes(TRANSACTION, **form) == {}
    assert transaction_changes(TRANSACTION, **form | {"amount": 120.0}) == {"amount": "-120.00"}
    assert transaction_changes(TRANSACTION, **form | {"income": True}) == {"amount": "100.00"}
    assert transaction_changes(
        TRANSACTION, **form | {"date": dt.date(2026, 12, 6), "description": " Mercado "}
    ) == {"date": "2026-12-06", "description": "Mercado"}


# --- Planejamento ---------------------------------------------------------------------------


def test_fix_panel_stays_closed_until_opened(planning: AppTest, fake_api: FakeApi) -> None:
    assert [e.label for e in planning.expander if "Corrigir" in e.label] == [
        "Corrigir ou excluir um lançamento"
    ]
    assert not [b for b in planning.button if b.label == "Salvar correção"]
    # fechado, nem busca as categorias
    assert not requests(fake_api, "GET", "/categories")


def test_fix_a_planning_entry(planning: AppTest, fake_api: FakeApi) -> None:
    app = open_fix(planning, "entry-fix-panel", "entry-fix", 11)
    assert text(app, "Descrição").value == "Notebook"

    text(app, "Descrição").set_value("Notebook Dell")
    number(app, "Valor previsto").set_value(399.9)
    app = click(app, "Salvar correção")

    [patch] = requests(fake_api, "PATCH", "/planning/entries/11")
    assert patch["json"] == {"description": "Notebook Dell", "expected_amount": "399.90"}
    assert not app.error
    # a escolha é gravada de novo: no navegador, o nome antigo faria a lista voltar ao
    # primeiro item, e "Excluir" pegaria o lançamento errado
    assert app.selectbox(key="entry-fix").value == 11
    assert "_keep_entry-fix" not in app.session_state


def test_undo_a_payment_made_by_mistake(planning: AppTest, fake_api: FakeApi) -> None:
    app = open_fix(planning, "entry-fix-panel", "entry-fix", 10)

    next(s for s in app.button_group if s.label == "Status").set_value("pending")
    click(app, "Salvar correção")

    [patch] = requests(fake_api, "PATCH", "/planning/entries/10")
    assert patch["json"] == {"status": "pending", "actual_amount": None}


def test_receivable_needs_a_person(planning: AppTest, fake_api: FakeApi) -> None:
    app = open_fix(planning, "entry-fix-panel", "entry-fix", 20)

    text(app, "Pessoa").set_value("  ")
    app = click(app, "Salvar correção")

    assert any("precisam da pessoa" in e.value for e in app.error)
    assert not requests(fake_api, "PATCH", "/planning/entries/20")


def test_delete_needs_confirmation_and_can_take_the_whole_purchase(
    planning: AppTest, fake_api: FakeApi
) -> None:
    app = open_fix(planning, "entry-fix-panel", "entry-fix", 11)
    button = next(b for b in app.button if b.label == "Excluir lançamento")
    assert button.disabled  # sem confirmar, não exclui

    app = run(
        next(s for s in app.button_group if s.label == "O que excluir").set_value(
            "Todas as parcelas desta compra"
        )
    )
    app = run(next(c for c in app.checkbox if c.label.startswith("Quero excluir")).check())
    app = click(app, "Excluir lançamento")

    [delete] = requests(fake_api, "DELETE", "/planning/entries/11")
    assert delete["params"] == {"whole_series": "true"}


def test_delete_a_single_entry(planning: AppTest, fake_api: FakeApi) -> None:
    app = open_fix(planning, "entry-fix-panel", "entry-fix", 15)
    # sem parcelas, não pergunta o que excluir
    assert not [s for s in app.button_group if s.label == "O que excluir"]

    box = next(c for c in app.checkbox if c.label.startswith("Quero excluir"))
    assert box.label == "Quero excluir: Freela · R$ 900,00"  # diz o que vai sumir
    app = run(box.check())
    click(app, "Excluir lançamento")

    [delete] = requests(fake_api, "DELETE", "/planning/entries/15")
    assert "params" not in delete


def test_viewer_cannot_fix_planning_entries(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": "viewer", "is_default": True}]
    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Planejamento")
    assert not [e for e in app.expander if "Corrigir" in e.label]


# --- Transações -----------------------------------------------------------------------------


@pytest.fixture
def transactions(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> AppTest:
    fake_api.routes[("PATCH", "/transactions/1")] = {}
    fake_api.routes[("DELETE", "/transactions/1")] = httpx.Response(204)
    return open_page(run(logged_in(AppTest.from_file(APP))), "Transações")


def test_fix_a_transaction(transactions: AppTest, fake_api: FakeApi) -> None:
    app = open_fix(transactions, "tx-fix-panel", "tx-fix", 1)

    text(app, "Descrição").set_value("Mercado do bairro")
    number(app, "Valor").set_value(120.0)
    app = click(app, "Salvar correção")

    [patch] = requests(fake_api, "PATCH", "/transactions/1")
    assert patch["json"] == {"description": "Mercado do bairro", "amount": "-120.00"}
    assert "_keep_tx-fix" not in app.session_state  # já aplicada na execução seguinte


def test_delete_a_transaction(transactions: AppTest, fake_api: FakeApi) -> None:
    app = open_fix(transactions, "tx-fix-panel", "tx-fix", 1)
    assert next(b for b in app.button if b.label == "Excluir transação").disabled

    app = run(next(c for c in app.checkbox if c.label.startswith("Quero excluir")).check())
    click(app, "Excluir transação")

    assert requests(fake_api, "DELETE", "/transactions/1")
