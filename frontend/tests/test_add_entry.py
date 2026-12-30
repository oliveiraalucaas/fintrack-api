"""O "Adicionar" com duas opções: despesa ou receita do mês, e a receber."""

from collections.abc import Callable
from typing import Any

import httpx
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, FakeApi, open_add
from tests.test_app import open_page, run

ENTRY = {"id": 99, "status": "paid", "description": "x", "expected_amount": "1.00"}


def field(app: AppTest, label: str) -> Any:
    for widgets in (app.text_input, app.number_input, app.selectbox, app.date_input):
        for widget in widgets:
            if widget.label == label:
                return widget
    raise AssertionError(f"campo {label!r} não está na tela")


def group(app: AppTest, label: str) -> Any:
    return next(g for g in app.button_group if g.label == label)


def save(app: AppTest) -> AppTest:
    return run(next(b for b in app.button if b.label == "Salvar").click())


def posted(fake_api: FakeApi) -> dict[str, Any]:
    [post] = [c for c in fake_api.calls if c[:2] == ("POST", "/planning/entries")]
    body: dict[str, Any] = post[2]["json"]
    return body


def opened(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> AppTest:
    fake_api.routes[("POST", "/planning/entries")] = {"series_id": None, "entries": [ENTRY]}
    return open_add(run(logged_in(AppTest.from_file(APP))))


def test_only_two_choices(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    app = opened(fake_api, logged_in)

    picker = group(app, "O que você quer registrar?")
    assert picker.options == ["Despesa ou receita", "A receber"]
    assert picker.value == "lancamento"
    assert group(app, "Tipo").options == ["Despesa", "Receita"]
    # receitas com pessoa e parcelas de devolução ficam só em "A receber"
    assert not [t for t in app.text_input if t.label.startswith("Pessoa")]


def test_paid_expense_from_an_account(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = opened(fake_api, logged_in)

    field(app, "Descrição").set_value("Mercado do bairro")
    field(app, "Valor (R$)").set_value(85.4)
    field(app, "Categoria").set_value(1)
    app = save(app)

    body = posted(fake_api)
    assert body["kind"] == "expense"
    assert body["status"] == "paid"
    assert (body["expected_amount"], body["actual_amount"]) == ("85.40", "85.40")
    assert (body["installment_current"], body["installment_total"]) == (1, 1)
    assert body["category_id"] == 1
    assert body["account_id"] == 1  # a primeira conta já vem marcada: entra no Painel
    assert not app.error


def test_pending_bill_has_no_account(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = opened(fake_api, logged_in)
    app = run(group(app, "Situação").set_value("pending"))

    assert not [s for s in app.selectbox if s.label == "De qual conta saiu"]
    assert any(d.label == "Vencimento" for d in app.date_input)
    field(app, "Descrição").set_value("Internet")
    field(app, "Valor (R$)").set_value(119.9)
    save(app)

    body = posted(fake_api)
    assert (body["status"], body["actual_amount"], body["account_id"]) == (
        "pending",
        None,
        None,
    )
    assert body["expected_amount"] == "119.90"


def test_installments_only_when_asked(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = opened(fake_api, logged_in)
    assert not [n for n in app.number_input if n.label == "Total de parcelas"]

    app = run(next(t for t in app.toggle if t.label == "É parcelado?").set_value(True))
    field(app, "Descrição").set_value("Geladeira")
    field(app, "Valor de cada parcela (R$)").set_value(350.0)
    field(app, "Total de parcelas").set_value(10)
    fake_api.routes[("POST", "/planning/entries")] = {"series_id": "s", "entries": [ENTRY] * 10}
    save(app)

    body = posted(fake_api)
    assert (body["installment_current"], body["installment_total"]) == (1, 10)
    assert body["expected_amount"] == "350.00"


def test_extra_income_is_a_receita(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/categories")] = [
        {"id": 1, "name": "Mercado", "kind": "expense"},
        {"id": 2, "name": "Freelance", "kind": "income"},
    ]
    app = opened(fake_api, logged_in)
    app = run(group(app, "Tipo").set_value("income"))

    assert group(app, "Situação").options == ["Recebido", "A receber"]
    assert not [t for t in app.toggle if t.label == "É parcelado?"]  # receita é do mês
    assert field(app, "Categoria").options == ["Sem categoria", "Freelance"]
    field(app, "Descrição").set_value("Freela de site")
    field(app, "Valor (R$)").set_value(1200.0)
    field(app, "Em qual conta entrou").select_index(1)  # "Não informar"
    save(app)

    body = posted(fake_api)
    assert (body["kind"], body["status"], body["account_id"]) == ("income", "paid", None)
    assert body["actual_amount"] == "1200.00"


def test_new_category_is_created_with_the_right_kind(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/categories")] = {"id": 9, "name": "Pets", "kind": "expense"}
    app = opened(fake_api, logged_in)

    field(app, "Descrição").set_value("Ração")
    field(app, "Valor (R$)").set_value(80.0)
    next(t for t in app.text_input if t.label == "Ou crie uma categoria").set_value("Pets")
    save(app)

    category = next(c for c in fake_api.calls if c[:2] == ("POST", "/categories"))
    assert category[2]["json"] == {"name": "Pets", "kind": "expense"}
    assert posted(fake_api)["category_id"] == 9


def test_missing_fields_are_explained(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = save(opened(fake_api, logged_in))

    assert app.error[0].value == "Preencha a descrição e o valor."
    assert not [c for c in fake_api.calls if c[0] == "POST"]


def test_api_error_is_shown(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    app = opened(fake_api, logged_in)
    fake_api.routes[("POST", "/planning/entries")] = httpx.Response(
        422, json={"detail": "account_id não corresponde a uma conta sua"}
    )

    field(app, "Descrição").set_value("Mercado")
    field(app, "Valor (R$)").set_value(10.0)
    app = save(app)

    assert "não corresponde a uma conta sua" in app.error[0].value


def test_no_accounts_still_saves_without_one(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/accounts")] = []
    app = opened(fake_api, logged_in)

    assert not [s for s in app.selectbox if s.label == "De qual conta saiu"]
    field(app, "Descrição").set_value("Feira")
    field(app, "Valor (R$)").set_value(42.0)
    save(app)

    assert posted(fake_api)["account_id"] is None


def test_planning_page_opens_on_expense(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_add(open_page(run(logged_in(AppTest.from_file(APP))), "Planejamento"))

    assert group(app, "O que você quer registrar?").value == "lancamento"
    assert group(app, "Tipo").value == "expense"
