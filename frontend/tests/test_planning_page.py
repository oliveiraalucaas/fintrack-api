import datetime as dt
import json
from collections.abc import Callable
from typing import Any

from streamlit.testing.v1 import AppTest

from tests.conftest import APP, FakeApi, echarts, open_add
from tests.test_app import open_page, run
from tests.test_workspaces_ui import CASA, as_member

ENTRY = {"id": 99, "status": "paid", "description": "x", "expected_amount": "1.00"}


def open_planning(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> AppTest:
    app = run(logged_in(AppTest.from_file(APP)))
    return open_page(app, "Planejamento")


def calls(fake_api: FakeApi, method: str, prefix: str) -> list[tuple[str, str, dict[str, Any]]]:
    return [c for c in fake_api.calls if c[0] == method and c[1].startswith(prefix)]


def test_planning_shows_spreadsheet_cards(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_planning(fake_api, logged_in)

    metrics = {m.label: m.value for m in app.metric}
    assert metrics == {
        "Entradas do mês": "R$ 8.100",
        "Renda total": "R$ 8.850",
        "Despesas do mês": "R$ 3.500",
        "Saldo atual": "R$ 4.600",
        "Previsão de sobra": "R$ 5.333",
        "A receber": "R$ 750",
    }
    assert any("39,7% da renda total comprometida" in c.value for c in app.caption)
    expenses = app.dataframe[0].value
    # o que importa primeiro, para caber na tela do celular
    assert list(expenses.columns)[:3] == ["Descrição", "Valor", "Status"]
    assert list(expenses["Valor"]) == ["R$ 1.800,00", "R$ 416,50"]  # real, ou o previsto
    assert list(expenses["Parcela"]) == ["", "4/12"]
    assert list(expenses["Status"]) == ["Pago", "Pendente"]
    widths = {k: v.get("width") for k, v in json.loads(app.dataframe[0].proto.columns).items()}
    # no celular (~350 px) descrição, valor e status cabem sem cortar "R$ 1.800,00"
    assert widths["Descrição"] == 150
    assert widths["Valor"] == widths["Previsto"] == 100
    assert widths["Status"] == "small"
    incomes = app.dataframe[1].value  # entradas lançadas, além do salário fixo
    assert list(incomes["Descrição"]) == ["Freela"]
    assert list(incomes["Valor"]) == ["R$ 900,00"]
    receivables = app.dataframe[2].value
    assert list(receivables.columns)[:2] == ["Pessoa", "Valor"]
    assert list(receivables["Pessoa"]) == ["Bruno"]
    assert not app.error


def test_month_selector_lists_months_with_data(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_planning(fake_api, logged_in)

    month = next(s for s in app.selectbox if s.label == "Mês")
    current = dt.date.today().strftime("%Y-%m")
    assert {"nov/2026", "dez/2026", "jan/2027"} <= set(month.options)
    assert month.value == current  # abre no mês atual, não no último com dados


def test_mark_expense_as_paid_with_actual_amount(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("PATCH", "/planning/entries/11")] = ENTRY
    app = open_planning(fake_api, logged_in)

    next(s for s in app.selectbox if s.label == "Lançamento").set_value(
        "Notebook · Eu · 4/12 · R$ 416,50"
    )
    next(n for n in app.number_input if n.label.startswith("Valor real pago")).set_value(420.0)
    run(next(b for b in app.button if b.label == "Marcar como pago com este valor").click())

    [patch] = calls(fake_api, "PATCH", "/planning/entries/")
    assert patch[1] == "/planning/entries/11"
    assert patch[2]["json"] == {"status": "paid", "actual_amount": "420.00"}


def test_mark_receivable_as_received(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("PATCH", "/planning/entries/20")] = ENTRY
    app = open_planning(fake_api, logged_in)

    run(next(b for b in app.button if b.label == "Marcar como recebido").click())

    [patch] = calls(fake_api, "PATCH", "/planning/entries/")
    assert patch[1] == "/planning/entries/20"
    assert patch[2]["json"] == {"status": "paid"}


def test_new_installment_entry(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("POST", "/planning/entries")] = {
        "series_id": "s",
        "entries": [ENTRY, ENTRY, ENTRY],
    }
    app = open_add(open_planning(fake_api, logged_in))  # no Planejamento abre em "Conta do mês"

    next(t for t in app.text_input if t.label == "Descrição").set_value("Geladeira")
    totals = [n for n in app.number_input if n.label == "Total de parcelas"]
    totals[0].set_value(3)
    next(n for n in app.number_input if n.label == "Valor previsto").set_value(350.0)
    run(next(b for b in app.button if b.label == "Salvar").click())

    [post] = calls(fake_api, "POST", "/planning/entries")
    body = post[2]["json"]
    assert body["kind"] == "expense"
    assert body["description"] == "Geladeira"
    assert body["installment_current"] == 1
    assert body["installment_total"] == 3
    assert body["expected_amount"] == "350.00"
    assert body["actual_amount"] is None
    assert body["person"] is None


def test_new_receivable(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("POST", "/planning/entries")] = {"series_id": None, "entries": [ENTRY]}
    app = open_add(open_planning(fake_api, logged_in), "receber")

    next(t for t in app.text_input if t.label == "Pessoa").set_value("Carla")
    next(n for n in app.number_input if n.label == "Valor da parcela").set_value(380.0)
    run(next(b for b in app.button if b.label == "Salvar").click())

    [post] = calls(fake_api, "POST", "/planning/entries")
    body = post[2]["json"]
    assert body["kind"] == "receivable"
    assert body["person"] == "Carla"
    assert body["expected_amount"] == "380.00"
    assert body["description"] == "A receber"


def test_api_validation_error_is_shown(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    import httpx

    fake_api.routes[("POST", "/planning/entries")] = httpx.Response(
        422, json={"detail": [{"msg": "Value error, informe o valor previsto ou o valor real"}]}
    )
    app = open_add(open_planning(fake_api, logged_in))

    run(next(b for b in app.button if b.label == "Salvar").click())

    assert "informe o valor previsto" in app.error[0].value


def test_empty_month(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    empty = dict(fake_api.routes[("GET", "/planning/summary")])
    empty.update(expenses=[], receivables=[], receivables_by_person=[], balance_evolution=[])
    fake_api.routes[("GET", "/planning/summary")] = empty
    app = open_planning(fake_api, logged_in)

    infos = [i.value for i in app.info]
    assert "Nenhuma despesa lançada neste mês." in infos
    assert "Nenhum valor pendente." in infos


def chart_with_future_month(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest], salary: str
) -> str:
    summary = dict(fake_api.routes[("GET", "/planning/summary")])
    summary["salary"] = salary
    summary["balance_evolution"] = [
        *summary["balance_evolution"],
        {"month": "2099-01", "balance": "-500.00"},
    ]
    fake_api.routes[("GET", "/planning/summary")] = summary
    app = open_planning(fake_api, logged_in)
    [(_spec, frame, _alt)] = echarts(app)
    return " ".join(frame["mes"])


def test_balance_chart_without_salary_stops_at_selected_month(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    spec = chart_with_future_month(fake_api, logged_in, "0.00")

    assert "dez/26" in spec
    assert "jan/99" not in spec


def test_balance_chart_with_salary_shows_future_months(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    spec = chart_with_future_month(fake_api, logged_in, "7200.00")

    assert "jan/99" in spec


def test_salary_section_shows_current_value(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_planning(fake_api, logged_in)

    assert any(e.label == "Seu salário fixo: R$ 7.200,00" for e in app.expander)
    assert any("todo dia 5, valendo desde jun/2026" in c.value for c in app.caption)
    amount = next(n for n in app.number_input if n.label == "Valor do salário")
    assert amount.value == 7200.0


def test_save_salary_from_selected_month(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("PUT", "/planning/salary")] = fake_api.routes[("GET", "/planning/salary")]
    app = open_planning(fake_api, logged_in)
    month = next(s for s in app.selectbox if s.label == "Mês").value

    next(n for n in app.number_input if n.label == "Valor do salário").set_value(8000.0)
    next(n for n in app.number_input if n.label == "Dia do pagamento").set_value(10)
    run(next(b for b in app.button if b.label.startswith("Salvar a partir de")).click())

    [put] = calls(fake_api, "PUT", "/planning/salary")
    assert put[2]["json"] == {"amount": "8000.00", "pay_day": 10, "effective_from": month}


def test_salary_not_defined(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/planning/salary")] = {
        "month": "2026-12",
        "current": None,
        "history": [],
    }
    app = open_planning(fake_api, logged_in)

    assert any(e.label == "Seu salário fixo: não definido" for e in app.expander)
    amount = next(n for n in app.number_input if n.label == "Valor do salário")
    assert amount.value is None


# --- dica de onde lançar -----------------------------------------------------------------


def add_button(app: AppTest) -> list[Any]:
    return [b for b in app.button if b.label == "Adicionar"]


def test_add_button_opens_on_the_month_bill(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_add(open_planning(fake_api, logged_in))

    picker = next(g for g in app.button_group if g.label == "O que você quer registrar?")
    assert picker.value == "conta"  # no Planejamento, o mais provável é uma conta do mês
    assert any(t.label == "Pessoa (opcional)" for t in app.text_input)
    tabs = [t.label for t in app.tabs]
    assert tabs[:4] == ["Despesas (2)", "Entradas (1)", "A receber (1)", "Evolução do saldo"]


def test_reader_gets_no_add_button(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": "viewer", "is_default": True}]

    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Planejamento")

    assert add_button(app) == []


def test_expense_status_is_edited_in_the_table(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_planning(fake_api, logged_in)

    [editor] = [e for e in app.dataframe if "plan-editor" in str(e.proto)]
    columns = json.loads(editor.proto.columns)
    assert columns["Status"]["type_config"]["type"] == "multiselect"
    assert not [b for b in app.button if b.label.startswith("Salvar") and "status" in b.label]
