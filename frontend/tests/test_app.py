import datetime as dt
from collections.abc import Callable, Iterator
from typing import Any

import api_client
import httpx
import pytest
from formatting import format_phone, month_before
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from tests.conftest import APP, FakeApi, echarts, open_add

# título do menu -> caminho na URL (o mesmo de PAGES em app.py)
PAGE_PATHS = {
    "Hoje": "hoje",
    "Painel": "painel",
    "Planejamento": "planejamento",
    "Transações": "transacoes",
    "Importar extrato": "importar",
    "Regras": "regras",
    "Exportar": "exportar",
    "Membros": "membros",
    "Configurações": "configuracoes",
    "Minha conta": "minha-conta",
    "Contas e categorias": "cadastros",
}
# endereço antigo -> título da página que ele abre agora
OPENS = {
    "Importar extrato": "Transações",
    "Regras": "Transações",
    "Exportar": "Painel",
    "Membros": "Configurações",
    "Minha conta": "Configurações",
    "Contas e categorias": "Configurações",
}


def open_page(app: AppTest, title: str) -> AppTest:
    """Abre uma página do menu como um clique faria.

    O AppTest.switch_page só acha páginas que são arquivos; as nossas são funções
    (st.Page(callable)), que o Streamlit identifica pelo hash do caminho na URL.
    """
    app._page_hash = calc_hash(PAGE_PATHS[title])
    return run(app)


def run(target: Any) -> AppTest:
    """Roda o app (ou o app depois de interagir com um widget) e falha se houver exceção."""
    app: AppTest = target.run(timeout=30)
    exceptions = app.get("exception")
    assert not exceptions, [e.value for e in exceptions]
    return app


@pytest.fixture
def stale_client() -> Iterator[None]:
    """O api_client de antes de um deploy, ainda em memória (sem o carimbo do arquivo
    atual e sem workspace_id). Depois do teste, o módulo volta a ser o de antes."""

    class StaleClient:
        def __init__(self, token: str | None = None, base_url: str | None = None) -> None:
            raise AssertionError("o app usou o cliente antigo")

    saved = dict(vars(api_client))
    api_client.FinTrackClient = StaleClient  # type: ignore[misc,assignment]
    del api_client.LOADED_MTIME
    yield
    vars(api_client).update(saved)


@pytest.mark.usefixtures("stale_client")
def test_new_app_with_stale_client_in_memory(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    """Um deploy no Streamlit Cloud troca os arquivos sem reiniciar o processo: o
    api_client antigo que ficou em memória não pode quebrar o app novo."""
    open_page(run(logged_in(AppTest.from_file(APP))), "Painel")

    assert ("GET", "/accounts") in [(method, path) for method, path, _ in fake_api.calls]


def test_unchanged_modules_are_not_reloaded(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    """Sem deploy, nada é recarregado: as classes continuam as mesmas para todas as
    sessões (um ApiError recriado não seria pego pelo except de outra sessão)."""
    error_class = api_client.ApiError

    run(logged_in(AppTest.from_file(APP)))

    assert api_client.ApiError is error_class


def test_login_page_and_demo_login(fake_api: FakeApi) -> None:
    app = run(AppTest.from_file(APP))
    assert app.title[0].value == "FinTrack"

    demo = next(b for b in app.button if b.label == "Entrar com a conta demo")
    run(demo.click())

    assert app.session_state["token"] == "token-falso"
    login_call = next(c for c in fake_api.calls if c[1] == "/auth/login")
    assert login_call[2]["data"] == {"username": "demo@fintrack.dev", "password": "demo1234"}
    assert app.header[0].value == "Hoje"  # a página inicial
    assert [m.value for m in app.metric] == ["R$ 7.233", "R$ 2.496", "R$ 5.333"]


def test_wrong_password_shows_error(fake_api: FakeApi) -> None:
    fake_api.routes[("POST", "/auth/login")] = httpx.Response(
        401, json={"detail": "e-mail ou senha incorretos"}
    )
    app = run(AppTest.from_file(APP))

    run(next(b for b in app.button if b.label == "Entrar com a conta demo").click())

    assert "token" not in app.session_state
    assert app.error[0].value == "e-mail ou senha incorretos"


@pytest.mark.parametrize("page", list(PAGE_PATHS))
def test_every_page_renders(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest], page: str
) -> None:
    app = run(logged_in(AppTest.from_file(APP)))

    open_page(app, page)

    assert app.header[0].value == OPENS.get(page, page)
    assert not app.error


def test_dashboard_shows_budget_status(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Painel")

    [(spec, _frame, alt)] = [c for c in echarts(app) if "Uso das metas" in c[2]]
    [mercado] = [d for d in spec["series"][0]["data"] if d["name"] == "Mercado"]
    assert "R$ 550,25 de R$ 500,00" in mercado["tooltip"]["formatter"]
    [track] = [d for d in spec["series"][1]["data"] if d["name"] == "Mercado"]
    assert "estourou" in track["label"]["formatter"]  # escrito ao lado: não só a cor
    assert "estourou: Mercado" in alt


def test_accepting_suggestion_creates_rule_and_recategorizes(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/rules")] = {"id": 99}
    fake_api.routes[("POST", "/transactions/recategorize")] = {"examined": 3, "updated": 3}
    app = run(logged_in(AppTest.from_file(APP)))
    open_page(app, "Regras")

    run(next(b for b in app.button if b.label == "Criar regra e recategorizar").click())

    created = next(c for c in fake_api.calls if c[:2] == ("POST", "/rules"))
    assert created[2]["json"] == {"pattern": "petz", "match_type": "word", "category_id": 1}
    assert app.success[0].value == "Regra criada; 3 transações atualizadas."


def test_expired_token_logs_out(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/planning/summary")] = httpx.Response(401, json={"detail": "expirado"})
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
    open_page(app, "Transações")

    frame: Any = app.dataframe[0].value
    assert frame.iloc[0].to_dict() == {
        "Data": "05/12/2026",
        "Descrição": "SUPERMERCADO",
        "Categoria": "Mercado",
        "Origem": "regra",
        "Conta": "Conta Nubank",
        "Valor": "-R$ 100,00",
    }
    # no celular só as primeiras colunas cabem: descrição e valor vêm antes
    assert list(frame.columns)[:2] == ["Descrição", "Valor"]


def test_metric_cards_are_in_a_responsive_grid(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    """Os cards ficam num st.grid com largura mínima: no celular caem em pares, sem CSS."""
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Painel")

    assert not [m for m in app.markdown if "<style" in m.value]
    assert [m.label for m in app.metric] == ["Receitas", "Despesas", "Saldo", "Taxa de poupança"]
    [grid] = [b for b in app.main.children.values() if getattr(b, "type", "") == "grid_container"]
    assert "min_column_width_px: 150" in str(grid.proto)
    assert [c.type for c in grid.children.values()] == ["metric"] * 4


def test_link_to_a_page_while_logged_out_opens_it_after_login(fake_api: FakeApi) -> None:
    # Um link salvo (/planejamento) mostra o login, sem "Page not found",
    # e depois de entrar abre a página pedida.
    app = open_page(AppTest.from_file(APP), "Planejamento")
    assert app.title[0].value == "FinTrack"

    run(next(b for b in app.button if b.label == "Entrar com a conta demo").click())

    assert app.header[0].value == "Planejamento"


def test_login_page_links_privacy_and_terms(fake_api: FakeApi) -> None:
    app = run(AppTest.from_file(APP))

    captions = " ".join(c.value for c in app.caption)
    assert "/privacidade)" in captions
    assert "/termos)" in captions


def delete_section(app: AppTest) -> tuple[Any, Any]:
    confirm = next(t for t in app.text_input if t.key == "delete_confirm")
    button = next(b for b in app.button if b.label == "Excluir minha conta")
    return confirm, button


def test_delete_account_needs_confirmation_then_logs_out(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("DELETE", "/users/me")] = httpx.Response(204)
    app = logged_in(AppTest.from_file(APP))
    app.session_state["user"] = {"id": 2, "email": "ana@example.com", "full_name": "Ana"}
    open_page(run(app), "Minha conta")

    confirm, button = delete_section(app)
    assert button.disabled  # sem digitar EXCLUIR não dá para clicar
    run(confirm.input("excluir"))
    _, button = delete_section(app)
    assert not button.disabled
    run(button.click())

    assert ("DELETE", "/users/me") in [(c[0], c[1]) for c in fake_api.calls]
    assert "token" not in app.session_state
    assert app.success[0].value == "Sua conta e todos os dados foram excluídos."
    assert any(b.label == "Entrar com a conta demo" for b in app.button)  # voltou ao login


def test_demo_account_has_no_delete_button(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Minha conta")

    assert not any(b.label == "Excluir minha conta" for b in app.button)
    assert any("não pode ser excluída" in c.value for c in app.caption)


def test_dashboard_compares_with_the_previous_period(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Painel")

    summaries = [c for c in fake_api.calls if c[1] == "/reports/summary"]
    now, before = summaries[-2][2]["params"], summaries[-1][2]["params"]
    start, end = (dt.date.fromisoformat(str(now[k])) for k in ("start_date", "end_date"))
    # os mesmos dias do mês anterior
    assert str(before["start_date"]) == str(month_before(start))
    assert str(before["end_date"]) == str(month_before(end))
    receitas = next(m for m in app.metric if m.label == "Receitas")
    assert receitas.proto.delta == "+R$ 0"  # o falso devolve o mesmo resumo


def test_budget_can_be_created_from_the_dashboard(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/budgets")] = []
    fake_api.routes[("POST", "/budgets")] = {"id": 8, "category_id": 1, "monthly_limit": "300.00"}
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Painel")

    next(n for n in app.number_input if n.label == "Limite por mês (R$)").set_value(300.0)
    run(next(b for b in app.button if b.label == "Salvar meta").click())

    created = next(c for c in fake_api.calls if c[:2] == ("POST", "/budgets"))
    assert created[2]["json"] == {"category_id": 1, "monthly_limit": "300.00"}


@pytest.mark.parametrize(
    ("day", "expected"),
    [("2026-12-24", "2026-11-24"), ("2026-03-31", "2026-02-28"), ("2026-01-15", "2025-12-15")],
)
def test_month_before(day: str, expected: str) -> None:
    assert month_before(dt.date.fromisoformat(day)) == dt.date.fromisoformat(expected)


def test_category_is_edited_in_the_table(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/categories")] = [
        {"id": 1, "name": "Mercado", "kind": "expense"},
        {"id": 2, "name": "Lazer", "kind": "expense"},
    ]
    fake_api.routes[("PATCH", "/transactions/1")] = {"id": 1}
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Transações")

    [editor] = [e for e in app.dataframe if "tx-editor" in str(e.proto)]
    assert "Categoria" in editor.value.columns
    assert not [b for b in app.button if b.label.startswith("Salvar 1")]  # nada mudou ainda


def test_import_history_is_in_portuguese(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/imports")] = [
        {
            "id": 5,
            "account_id": 1,
            "filename": "extrato.csv",
            "format": "nubank_card_csv",
            "total_rows": 3,
            "imported_count": 2,
            "duplicate_count": 1,
            "error_count": 0,
            "created_by_id": 1,
            "created_by_name": "Usuária Demo",
            "created_at": "2026-12-10T15:30:00Z",
        }
    ]
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Importar extrato")

    frame = app.dataframe[0].value
    assert list(frame.columns) == [
        "Quando",
        "Arquivo",
        "Formato",
        "Importadas",
        "Já existiam",
        "Com erro",
        "Por",
    ]
    assert frame.iloc[0]["Formato"] == "Nubank fatura (CSV)"
    assert frame.iloc[0]["Quando"] == "10/12/2026 12:30"  # horário de Brasília
    undo = next(s for s in app.selectbox if s.label == "Importação")
    assert undo.options == ["10/12/2026 12:30 · extrato.csv"]


def test_rule_is_created_from_the_screen(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/rules")] = {"id": 9}
    fake_api.routes[("POST", "/transactions/recategorize")] = {"examined": 1, "updated": 1}
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Regras")

    rules = app.dataframe[-1].value
    assert rules.iloc[0]["Tipo"] == "palavra inteira"
    next(t for t in app.text_input if t.label == "Texto na descrição").input("ifood")
    run(next(b for b in app.button if b.label == "Criar regra").click())

    created = next(c for c in fake_api.calls if c[:2] == ("POST", "/rules"))
    assert created[2]["json"] == {
        "pattern": "ifood",
        "match_type": "word",
        "category_id": 1,
        "priority": 0,
    }


def test_demo_is_the_main_button_on_the_login_page(fake_api: FakeApi) -> None:
    app = run(AppTest.from_file(APP))

    demo = next(b for b in app.button if b.label == "Entrar com a conta demo")
    assert demo.proto.type == "primary"
    assert [t.label for t in app.tabs] == ["Entrar", "Criar conta"]


def test_account_is_created_from_the_screen(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/accounts")] = {"id": 2, "name": "Inter", "type": "checking"}
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Contas e categorias")

    assert app.dataframe[0].value.iloc[0]["Tipo"] == "conta corrente"
    next(t for t in app.text_input if t.label == "Nome" and t.key != "category-name").input("Inter")
    run(next(b for b in app.button if b.label == "Criar conta").click())

    created = next(c for c in fake_api.calls if c[:2] == ("POST", "/accounts"))
    assert created[2]["json"] == {"name": "Inter", "type": "checking"}


def test_first_steps_show_what_is_missing(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/accounts")] = []
    fake_api.routes[("GET", "/budgets")] = []
    app = logged_in(AppTest.from_file(APP))
    app.session_state["user"] = {"id": 2, "email": "ana@example.com", "full_name": "Ana"}
    run(app)

    labels = [b.label for b in app.button]
    assert "**Crie uma conta**" in labels
    assert "**Dê um limite por mês a uma categoria**" in labels


@pytest.mark.parametrize(
    ("step", "header", "state"),
    [
        ("first-step-1", "Configurações", {"secao": "cadastros"}),
        ("first-step-2", "Transações", {"aba": "importar"}),
        ("first-step-3", "Painel", {}),
    ],
)
def test_first_steps_open_where_each_one_is_done(
    fake_api: FakeApi,
    logged_in: Callable[[AppTest], AppTest],
    step: str,
    header: str,
    state: dict[str, Any],
) -> None:
    fake_api.routes[("GET", "/accounts")] = []
    fake_api.routes[("GET", "/budgets")] = []
    app = logged_in(AppTest.from_file(APP))
    app.session_state["user"] = {"id": 2, "email": "ana@example.com", "full_name": "Ana"}
    app = run(app)

    app = run(app.button(key=step).click())

    assert app.header[0].value == header
    for key, value in state.items():
        assert app.session_state[key] == value


def test_done_steps_are_not_buttons(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/budgets")] = []  # tem conta e transações; falta a meta
    app = logged_in(AppTest.from_file(APP))
    app.session_state["user"] = {"id": 2, "email": "ana@example.com", "full_name": "Ana"}
    app = run(app)

    assert any("~~Crie uma conta~~" in m.value for m in app.markdown)
    assert [b.label for b in app.button if b.key and b.key.startswith("first-step")] == [
        "**Dê um limite por mês a uma categoria**"
    ]


def test_demo_gets_no_first_steps(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/budgets")] = []
    app = run(logged_in(AppTest.from_file(APP)))

    assert not [m for m in app.markdown if "Crie uma conta" in m.value]


def month_picker(app: AppTest) -> Any:
    return next(s for s in app.sidebar.selectbox if s.label == "Mês")


def test_sidebar_month_drives_the_dashboard(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Painel")
    assert month_picker(app).value == dt.date.today().strftime("%Y-%m")

    fake_api.calls.clear()
    past = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).replace(day=1)
    app = run(month_picker(app).set_value(past.strftime("%Y-%m")))

    summary = next(c for c in fake_api.calls if c[1] == "/reports/summary")[2]["params"]
    assert str(summary["start_date"]) == str(past)  # mês passado: inteiro
    assert dt.date.fromisoformat(str(summary["end_date"])).month == past.month
    status = next(c for c in fake_api.calls if c[1] == "/budgets/status")[2]["params"]
    assert status["month"] == past.strftime("%Y-%m")  # as metas também seguem o mês


def test_sidebar_month_is_kept_across_pages(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = run(logged_in(AppTest.from_file(APP)))
    app = run(month_picker(app).set_value("2026-11"))

    fake_api.calls.clear()
    app = open_page(app, "Planejamento")

    plan = [c[2]["params"] for c in fake_api.calls if c[1] == "/planning/summary"]
    assert plan and all(p["month"] == "2026-11" for p in plan)
    assert month_picker(app).value == "2026-11"


def test_custom_period_asks_for_the_dates(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Painel")
    app = run(month_picker(app).set_value("personalizado"))

    [period] = [d for d in app.sidebar.date_input if d.label == "Período"]
    app = run(period.set_value((dt.date(2026, 3, 1), dt.date(2026, 3, 15))))
    summary = [c for c in fake_api.calls if c[1] == "/reports/summary"][-2][2]["params"]
    assert (str(summary["start_date"]), str(summary["end_date"])) == ("2026-03-01", "2026-03-15")


@pytest.mark.parametrize(
    ("page", "default"), [("Painel", "transacao"), ("Transações", "transacao")]
)
def test_add_button_is_on_every_page(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest], page: str, default: str
) -> None:
    app = open_add(open_page(run(logged_in(AppTest.from_file(APP))), page))

    picker = next(g for g in app.button_group if g.label == "O que você quer registrar?")
    assert picker.value == default
    assert any(t.label == "Descrição" for t in app.text_input)


def test_new_transaction_creates_the_category_on_the_way(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/categories")] = {"id": 9, "name": "Pets", "kind": "expense"}
    fake_api.routes[("POST", "/transactions")] = {"id": 50}
    app = open_add(run(logged_in(AppTest.from_file(APP))))

    next(t for t in app.text_input if t.label == "Descrição").set_value("Ração")
    next(n for n in app.number_input if n.label == "Valor (R$)").set_value(80.0)
    next(t for t in app.text_input if t.key == "tx-new-category").set_value("Pets")
    run(next(b for b in app.button if b.label == "Salvar").click())

    category = next(c for c in fake_api.calls if c[:2] == ("POST", "/categories"))
    assert category[2]["json"] == {"name": "Pets", "kind": "expense"}
    created = next(c for c in fake_api.calls if c[:2] == ("POST", "/transactions"))
    assert created[2]["json"]["category_id"] == 9
    assert created[2]["json"]["amount"] == "-80.00"


def test_first_transaction_creates_the_account(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/accounts")] = []
    fake_api.routes[("POST", "/accounts")] = {"id": 3, "name": "Carteira", "type": "cash"}
    fake_api.routes[("POST", "/transactions")] = {"id": 50}
    app = open_add(run(logged_in(AppTest.from_file(APP))))

    next(t for t in app.text_input if t.label == "Nome da conta").set_value("Carteira")
    next(s for s in app.selectbox if s.label == "Tipo da conta").set_value("cash")
    next(t for t in app.text_input if t.label == "Descrição").set_value("Feira")
    next(n for n in app.number_input if n.label == "Valor (R$)").set_value(42.0)
    run(next(b for b in app.button if b.label == "Salvar").click())

    account = next(c for c in fake_api.calls if c[:2] == ("POST", "/accounts"))
    assert account[2]["json"] == {"name": "Carteira", "type": "cash"}
    created = next(c for c in fake_api.calls if c[:2] == ("POST", "/transactions"))
    assert created[2]["json"]["account_id"] == 3


def test_budget_can_create_its_category(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/categories")] = {"id": 9, "name": "Pets", "kind": "expense"}
    fake_api.routes[("POST", "/budgets")] = {"id": 8, "category_id": 9, "monthly_limit": "200.00"}
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Painel")

    next(t for t in app.text_input if t.key == "budget-new-category").set_value("Pets")
    run(next(b for b in app.button if b.label == "Salvar meta").click())

    created = next(c for c in fake_api.calls if c[:2] == ("POST", "/budgets"))
    assert created[2]["json"]["category_id"] == 9


IMPORTED = {
    "id": 7,
    "account_id": 1,
    "filename": "fatura.csv",
    "format": "nubank_card_csv",
    "total_rows": 3,
    "imported_count": 3,
    "duplicate_count": 0,
    "error_count": 0,
    "created_by_id": 1,
    "created_by_name": "Usuária Demo",
    "created_at": "2026-12-20T12:00:00Z",
    "errors": [],
}


def uncategorized(import_id: int, n: int) -> dict[str, Any]:
    return {
        "id": 100 + n,
        "date": "2026-12-10",
        "description": f"LOJA {n}",
        "category_id": None,
        "categorized_by": None,
        "account_id": 1,
        "amount": "-10.00",
        "import_id": import_id,
    }


def after_import(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> AppTest:
    app = run(logged_in(AppTest.from_file(APP)))
    app.session_state["last_import"] = {
        **IMPORTED,
        "workspace_id": app.session_state["workspace_id"],
    }
    return open_page(app, "Importar extrato")


def test_import_shows_only_its_uncategorized_rows(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/transactions")] = {
        # duas desta importação e uma de outra: só as duas aparecem
        "items": [uncategorized(7, 1), uncategorized(7, 2), uncategorized(3, 3)],
        "total": 3,
    }
    app = after_import(fake_api, logged_in)

    assert any("Faltam 2 sem categoria" in m.value for m in app.markdown)
    [editor] = [e for e in app.dataframe if "import-editor" in str(e.proto)]
    assert list(editor.value["Descrição"]) == ["LOJA 1", "LOJA 2"]
    assert any("Regras sugeridas" in m.value for m in app.markdown)
    asked = [c for c in fake_api.calls if c[1] == "/transactions"][-1][2]["params"]
    assert asked["uncategorized"] is True and asked["account_id"] == 1


def test_import_with_everything_categorized_says_so(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/transactions")] = {"items": [], "total": 0}
    app = after_import(fake_api, logged_in)

    assert any("Tudo categorizado pelas regras" in s.value for s in app.success)
    assert not [e for e in app.dataframe if "import-editor" in str(e.proto)]


def test_import_result_closes_with_done(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/transactions")] = {"items": [], "total": 0}
    app = after_import(fake_api, logged_in)

    app = run(next(b for b in app.button if b.label == "Concluir").click())

    assert "last_import" not in app.session_state
    assert not any("Extrato importado" in m.value for m in app.markdown)


def test_dashboard_card_opens_the_filtered_transactions(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Painel")

    app = run(next(b for b in app.button if b.label == "Ver despesas").click())

    assert app.header[0].value == "Transações"
    assert next(s for s in app.selectbox if s.label == "Tipo").value == "Despesas"
    listed = [c for c in fake_api.calls if c[1] == "/transactions"][-1][2]["params"]
    assert listed["kind"] == "expense"


def test_transactions_can_be_filtered_by_category(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Transações")

    app = run(next(s for s in app.selectbox if s.label == "Categoria").set_value(1))

    listed = [c for c in fake_api.calls if c[1] == "/transactions"][-1][2]["params"]
    assert listed["category_id"] == 1


def bill(entry_id: int, days: int, status: str = "pending") -> dict[str, Any]:
    return {
        "id": entry_id,
        "kind": "expense",
        "status": status,
        "description": f"Conta {entry_id}",
        "due_date": str(dt.date.today() + dt.timedelta(days=days)),
        "expected_amount": "100.00",
        "actual_amount": None,
        "person": None,
        "installment_label": None,
    }


def today_with_bills(fake_api: FakeApi, *bills: dict[str, Any]) -> None:
    summary = dict(fake_api.routes[("GET", "/planning/summary")])
    summary["expenses"] = list(bills)
    fake_api.routes[("GET", "/planning/summary")] = summary


def test_today_lists_late_and_upcoming_bills(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    # atrasada, daqui a 3 dias, já paga e longe demais: só as duas primeiras aparecem
    today_with_bills(fake_api, bill(1, -2), bill(2, 3), bill(3, 1, "paid"), bill(4, 20))
    app = run(logged_in(AppTest.from_file(APP)))

    text = " ".join(m.value for m in app.markdown)
    assert "**Conta 1**" in text and "Atrasada desde" in text
    assert "**Conta 2**" in text and "Vence em 3 dias" in text
    assert "Conta 3" not in text and "Conta 4" not in text
    assert len([b for b in app.button if b.label == "Paguei"]) == 2


def test_today_marks_a_bill_as_paid(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    today_with_bills(fake_api, bill(1, 0))
    fake_api.routes[("PATCH", "/planning/entries/1")] = bill(1, 0, "paid")
    app = run(logged_in(AppTest.from_file(APP)))

    run(next(b for b in app.button if b.label == "Paguei").click())

    patch = next(c for c in fake_api.calls if c[:2] == ("PATCH", "/planning/entries/1"))
    assert patch[2]["json"] == {"status": "paid"}


def test_today_sends_to_the_uncategorized_transactions(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    listed = dict(fake_api.routes[("GET", "/transactions")])
    fake_api.routes[("GET", "/transactions")] = {**listed, "total": 4}
    app = run(logged_in(AppTest.from_file(APP)))
    assert any("4 transações" in m.value for m in app.markdown)

    app = run(next(b for b in app.button if b.label == "Categorizar").click())

    assert app.header[0].value == "Transações"
    assert next(c for c in app.checkbox if c.label == "Só sem categoria").value is True


def help_steps(app: AppTest) -> list[str]:
    return [m.value for m in app.markdown if m.value.startswith("**") and ". " in m.value[:6]]


def test_help_opens_alone_once_for_the_demo(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = logged_in(AppTest.from_file(APP))
    app.session_state["help_seen"] = False
    app = run(app)

    steps = help_steps(app)
    assert len(steps) == 8
    assert steps[0].startswith("**1. Escolha o workspace e o mês**")
    assert steps[7].startswith("**8. Divida com alguém**")
    # passo 1 é o menu lateral: não tem para onde ir
    assert len([b for b in app.button if b.label == "Ir para lá"]) == 7

    app = run(next(b for b in app.sidebar.button if b.label == "Como usar").click())
    assert len(help_steps(app)) == 8  # o botão abre de novo
    app = run(app)
    assert help_steps(app) == []  # e sozinho não abre mais


def test_help_opens_alone_for_a_new_user_only(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    user = {"id": 2, "email": "nova@exemplo.com", "full_name": "Nova"}
    fake_api.routes[("GET", "/users/me")] = user
    app = logged_in(AppTest.from_file(APP))
    app.session_state["user"] = user
    app.session_state["help_seen"] = False
    assert help_steps(run(app)) == []  # já tem contas

    fake_api.routes[("GET", "/accounts")] = []
    app = logged_in(AppTest.from_file(APP))
    app.session_state["user"] = user
    app.session_state["help_seen"] = False
    assert len(help_steps(run(app))) == 8


@pytest.mark.parametrize(
    ("step", "header", "state"),
    [
        ("help-go-2", "Configurações", {"secao": "cadastros"}),
        ("help-go-3", "Transações", {"aba": "importar"}),
        ("help-go-4", "Transações", {"aba": "lista", "tx-uncategorized": True}),
        ("help-go-6", "Planejamento", {}),
        ("help-go-8", "Configurações", {"secao": "membros"}),
    ],
)
def test_help_steps_go_to_the_right_place(
    fake_api: FakeApi,
    logged_in: Callable[[AppTest], AppTest],
    step: str,
    header: str,
    state: dict[str, Any],
) -> None:
    app = run(logged_in(AppTest.from_file(APP)))
    app = run(next(b for b in app.sidebar.button if b.label == "Como usar").click())

    app = run(app.button(key=step).click())

    assert app.header[0].value == header
    for key, value in state.items():
        assert app.session_state[key] == value


def my_account(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest], **settings: Any
) -> AppTest:
    current = dict(fake_api.routes[("GET", "/users/me/notifications")])
    fake_api.routes[("GET", "/users/me/notifications")] = {**current, **settings}
    app = logged_in(AppTest.from_file(APP))
    app.session_state["user"] = {"id": 2, "email": "ana@example.com", "full_name": "Ana"}
    return open_page(run(app), "Minha conta")


def test_email_notifications_are_turned_on(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("PUT", "/users/me/notifications")] = {}
    app = my_account(fake_api, logged_in)

    next(t for t in app.toggle if t.label == "Receber por e-mail").set_value(True)
    next(n for n in app.number_input if n.label.startswith("Avisar das contas")).set_value(5)
    run(next(b for b in app.button if b.label == "Salvar avisos").click())

    put = next(c for c in fake_api.calls if c[:2] == ("PUT", "/users/me/notifications"))
    assert put[2]["json"] == {
        "email_enabled": True,
        "days_ahead": 5,
        "whatsapp_enabled": False,
        "whatsapp_number": None,
    }
    assert app.success[0].value == "Avisos ligados."


def test_test_email_is_sent(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("POST", "/users/me/notifications/test")] = {
        "to": "ana@example.com",
        "bills": 2,
        "budgets": 1,
    }
    app = my_account(fake_api, logged_in)

    run(next(b for b in app.button if b.label == "Mandar um e-mail de teste").click())

    assert "Enviado para ana@example.com: 2 conta(s) e 1 meta(s)" in app.success[0].value


def test_test_email_is_off_outside_the_allowlist(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = my_account(fake_api, logged_in, can_receive=False)

    assert next(b for b in app.button if b.label == "Mandar um e-mail de teste").disabled
    assert any("modo de teste" in i.value for i in app.info)


def test_whatsapp_is_turned_on_with_the_number(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("PUT", "/users/me/notifications")] = {}
    app = my_account(fake_api, logged_in)

    next(t for t in app.toggle if t.label == "Receber pelo WhatsApp").set_value(True)
    next(t for t in app.text_input if t.label.startswith("Número do WhatsApp")).input(
        " (11) 99999-0000 "
    )
    run(next(b for b in app.button if b.label == "Salvar avisos").click())

    put = next(c for c in fake_api.calls if c[:2] == ("PUT", "/users/me/notifications"))
    assert put[2]["json"]["whatsapp_enabled"] is True
    assert put[2]["json"]["whatsapp_number"] == "(11) 99999-0000"
    assert app.success[0].value == "Avisos ligados."


def test_saved_number_is_shown_and_test_whatsapp_is_sent(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/users/me/notifications/test/whatsapp")] = {
        "to": "5511999990000",
        "bills": 1,
        "budgets": 0,
    }
    app = my_account(fake_api, logged_in, whatsapp_enabled=True, whatsapp_number="5511999990000")

    number = next(t for t in app.text_input if t.label.startswith("Número do WhatsApp"))
    assert number.value == "(11) 99999-0000"
    run(next(b for b in app.button if b.label == "Mandar um WhatsApp de teste").click())
    assert "Enviado para (11) 99999-0000: 1 conta(s)" in app.success[0].value


def test_test_whatsapp_needs_a_saved_number_and_the_server(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = my_account(fake_api, logged_in)
    assert next(b for b in app.button if b.label == "Mandar um WhatsApp de teste").disabled

    app = my_account(
        fake_api, logged_in, whatsapp_number="5511999990000", whatsapp_configured=False
    )
    assert next(b for b in app.button if b.label == "Mandar um WhatsApp de teste").disabled
    assert any("pelo WhatsApp ainda não" in c.value for c in app.caption)


@pytest.mark.parametrize(
    ("digits", "shown"),
    [(None, ""), ("551133334444", "(11) 3333-4444"), ("14155550100", "+14155550100")],
)
def test_format_phone(digits: str | None, shown: str) -> None:
    assert format_phone(digits) == shown


def test_demo_has_no_email_settings(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Minha conta")

    assert any("não recebe avisos" in c.value for c in app.caption)
    assert not any(t.label.startswith("Receber") for t in app.toggle)
    assert not any(c[1] == "/users/me/notifications" for c in fake_api.calls)
