"""Importar a planilha no Planejamento: a prévia vem primeiro, e só o clique grava."""

from collections.abc import Callable
from typing import Any

from streamlit.testing.v1 import AppTest

from tests.conftest import APP, FakeApi
from tests.test_app import open_page, run
from tests.test_workspaces_ui import CASA, PESSOAL, as_member, workspace_header

PREVIEW: dict[str, Any] = {
    "dry_run": True,
    "rows": 5,
    "new_entries": 4,
    "duplicates": 1,
    "expenses": 1,
    "expenses_total": "120.00",
    "incomes": 0,
    "incomes_total": "0.00",
    "receivables": 3,
    "receivables_total": "750.00",
    "first_due_date": "2026-07-10",
    "last_due_date": "2026-09-10",
    "people": ["Carla", "João"],
    "warnings": ['1 linha(s) sem descrição entraram como "Sem descrição" (A_Receber 4)'],
    "error_count": 0,
    "errors": [],
}
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SHEET = ("planilha.xlsx", b"conteudo da planilha", XLSX_TYPE)


def sheet_routes(fake_api: FakeApi, preview: dict[str, Any]) -> None:
    def answer(params: dict[str, str], **_: Any) -> dict[str, Any]:
        return preview if params["dry_run"] == "true" else {**preview, "dry_run": False}

    fake_api.routes[("POST", "/planning/import")] = answer


def import_calls(fake_api: FakeApi) -> list[str]:
    """O dry_run de cada pedido de importação, na ordem."""
    return [c[2]["params"]["dry_run"] for c in fake_api.calls if c[1] == "/planning/import"]


def upload_sheet(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> AppTest:
    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Planejamento")
    return run(app.file_uploader[0].set_value(SHEET))


def import_buttons(app: AppTest) -> list[str]:
    return [b.label for b in app.button if b.label.startswith("Importar")]


def test_preview_comes_first_then_the_click_imports(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    sheet_routes(fake_api, PREVIEW)

    app = upload_sheet(fake_api, logged_in)

    assert import_calls(fake_api) == ["true"]  # só a prévia, nada gravado
    upload = next(c for c in fake_api.calls if c[1] == "/planning/import")
    assert upload[2]["files"]["file"] == ("planilha.xlsx", b"conteudo da planilha")
    text = " ".join(m.value for m in app.markdown)
    assert "**4 lançamento(s) novo(s)** no workspace **Pessoal**" in text
    assert "1 despesa(s) (R$ 120,00), 3 a receber (R$ 750,00)" in text
    assert "De jul/2026 a set/2026" in text
    assert "Pessoas: Carla, João" in text
    assert "1 linha(s) já estavam no planejamento" in text
    assert [w.value for w in app.main.warning] == PREVIEW["warnings"]

    app = run(app)  # cada clique roda a página de novo: a prévia não é pedida outra vez
    assert import_calls(fake_api) == ["true"]

    [label] = import_buttons(app)
    assert label == "Importar 4 lançamento(s)"
    app = run(next(b for b in app.button if b.label == label).click())

    assert import_calls(fake_api) == ["true", "false"]
    assert [s.value for s in app.success] == [
        "Planilha importada: 4 lançamento(s) novo(s) em Pessoal."
    ]
    assert app.file_uploader[0].value is None  # o campo volta vazio
    assert not import_buttons(app)


def test_errors_are_listed_and_nothing_can_be_imported(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    errors = [{"sheet": "A_Receber", "line": 7, "message": "data vazia"}]
    sheet_routes(fake_api, {**PREVIEW, "error_count": 51, "errors": errors})

    app = upload_sheet(fake_api, logged_in)

    assert "51 linha(s) com erro" in app.error[0].value
    assert app.dataframe[-1].value.to_dict("records") == [
        {"Aba": "A_Receber", "Linha": 7, "Erro": "data vazia"}
    ]
    assert any(c.value == "Mostrando as primeiras 1." for c in app.caption)
    assert not import_buttons(app)


def test_sheet_already_imported_has_nothing_to_do(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    nothing_new = {**PREVIEW, "new_entries": 0, "duplicates": 5, "expenses": 0, "receivables": 0}
    sheet_routes(fake_api, {**nothing_new, "first_due_date": None, "last_due_date": None})

    app = upload_sheet(fake_api, logged_in)

    assert [i.value for i in app.info if "Nada novo" in i.value] == [
        "Nada novo: as 5 linha(s) da planilha já estão no planejamento."
    ]
    assert not import_buttons(app)


def test_new_preview_after_changing_workspace(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    """As duplicatas dependem do workspace: a prévia de um não vale para o outro."""
    fake_api.routes[("GET", "/workspaces")] = [PESSOAL, CASA]
    sheet_routes(fake_api, PREVIEW)
    app = upload_sheet(fake_api, logged_in)

    app = run(app.sidebar.selectbox(key="workspace_id").set_value(2))

    assert import_calls(fake_api) == ["true", "true"]
    assert workspace_header(fake_api, "/planning/import") == "2"
    assert "no workspace **Casa**" in " ".join(m.value for m in app.markdown)


def test_import_section_opens_when_the_planning_is_empty(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    def section(app: AppTest) -> Any:
        return next(e for e in app.expander if e.label.startswith("Importar planilha"))

    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Planejamento")
    assert section(app).proto.expanded is False

    empty = {**fake_api.routes[("GET", "/planning/summary")], "available_months": []}
    fake_api.routes[("GET", "/planning/summary")] = empty
    assert section(run(app)).proto.expanded is True


def test_public_demo_cannot_import_a_sheet(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Planejamento")

    assert not app.get("file_uploader")
    assert any("crie uma conta para importar a sua planilha" in i.value for i in app.info)


def test_viewer_cannot_import_a_sheet(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": "viewer", "is_default": True}]

    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Planejamento")

    assert not app.get("file_uploader")
    assert not [e for e in app.expander if e.label.startswith("Importar planilha")]


# --- histórico e desfazer ------------------------------------------------------------------

HISTORY = [
    {
        "id": 7,
        "created_at": "2026-12-22T23:15:00Z",
        "created_by_id": 1,
        "created_by_name": "Bia Rocha",
        "entry_count": 40,
        "remaining_entries": 37,
        "first_due_date": "2026-03-01",
        "last_due_date": "2026-10-15",
    },
    {
        "id": 3,
        "created_at": "2026-12-20T13:05:00+00:00",
        "created_by_id": None,
        "created_by_name": None,
        "entry_count": 4,
        "remaining_entries": 4,
        "first_due_date": "2026-08-05",
        "last_due_date": "2026-08-05",
    },
]


def with_history(fake_api: FakeApi) -> None:
    fake_api.routes[("GET", "/planning/imports")] = HISTORY
    for record in HISTORY:
        deleted = {"deleted_entries": record["remaining_entries"]}
        fake_api.routes[("DELETE", f"/planning/imports/{record['id']}")] = deleted


def deletes(fake_api: FakeApi) -> list[str]:
    return [c[1] for c in fake_api.calls if c[0] == "DELETE"]


def click(app: AppTest, label: str) -> AppTest:
    return run(next(b for b in app.button if b.label == label).click())


def open_with_history(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> AppTest:
    with_history(fake_api)
    return open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Planejamento")


def test_history_lists_each_import(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_with_history(fake_api, logged_in)

    frame = next(d.value for d in app.dataframe if "Quando" in d.value.columns)
    assert frame.to_dict("records") == [
        {
            "Quando": "22/12/2026 20:15",  # horário de Brasília
            "Lançamentos": "37 de 40",  # 3 foram apagados à mão depois
            "Período": "mar/2026 a out/2026",
            "Por": "Bia Rocha",
        },
        {
            "Quando": "20/12/2026 10:05",
            "Lançamentos": "4",
            "Período": "ago/2026",
            "Por": "(saiu do app)",
        },
    ]


def test_undo_asks_before_deleting(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = click(open_with_history(fake_api, logged_in), "Desfazer esta importação")

    assert deletes(fake_api) == []
    assert any("apaga os 37 lançamento(s)" in w.value for w in app.main.warning)

    app = click(app, "Sim, desfazer")

    assert deletes(fake_api) == ["/planning/imports/7"]
    assert [s.value for s in app.success] == ["Importação desfeita: 37 lançamento(s) apagado(s)."]


def test_undo_can_be_cancelled(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    app = click(open_with_history(fake_api, logged_in), "Desfazer esta importação")

    app = click(app, "Cancelar")

    assert deletes(fake_api) == []
    assert not [w for w in app.main.warning if "apaga os" in w.value]
    assert [b.label for b in app.button if b.label == "Desfazer esta importação"]


def test_choosing_another_import_needs_a_new_confirmation(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = click(open_with_history(fake_api, logged_in), "Desfazer esta importação")

    app = run(app.selectbox(key="sheet-undo-choice").set_value(3))

    assert not [b for b in app.button if b.label == "Sim, desfazer"]
    app = click(click(app, "Desfazer esta importação"), "Sim, desfazer")
    assert deletes(fake_api) == ["/planning/imports/3"]


def test_undo_refreshes_the_preview(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    """Depois de desfazer, as linhas da planilha deixam de ser duplicatas: nova prévia."""
    with_history(fake_api)
    sheet_routes(fake_api, PREVIEW)
    app = upload_sheet(fake_api, logged_in)
    assert import_calls(fake_api) == ["true"]

    click(click(app, "Desfazer esta importação"), "Sim, desfazer")

    assert import_calls(fake_api) == ["true", "true"]


def place_of(block: Any, label: str, at: tuple[int, ...] = ()) -> tuple[int, ...] | None:
    """Onde a seção com esse título está no layout (é por aí que o navegador a reconhece)."""
    for index, child in getattr(block, "children", {}).items():
        if getattr(child, "type", None) == "expander" and child.label == label:
            return (*at, index)
        if found := place_of(child, label, (*at, index)):
            return found
    return None


def test_undo_right_after_importing_keeps_the_section_in_place(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    """O aviso da importação some no clique seguinte. Se tudo abaixo dele mudasse de
    posição, o navegador recriaria a seção fechada e a confirmação ficaria escondida."""
    app = open_with_history(fake_api, logged_in)
    notice = "Planilha importada: 4 lançamento(s) novo(s) em Pessoal."
    app.session_state["notice"] = notice
    app = run(app)
    assert [s.value for s in app.main.success] == [notice]
    section = "Importar planilha do Google Sheets"
    before = place_of(app.main, section)
    assert before is not None

    app = click(app, "Desfazer esta importação")

    assert not app.main.success  # o aviso já saiu
    assert any("apaga os 37 lançamento(s)" in w.value for w in app.main.warning)
    assert place_of(app.main, section) == before


def test_no_history_before_the_first_import(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Planejamento")

    assert not [m for m in app.markdown if m.value == "**Importações feitas**"]
    assert not [b for b in app.button if b.label == "Desfazer esta importação"]


def test_template_download_is_offered_without_fetching_it_up_front(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Planejamento")

    labels = [b.proto.label for b in app.get("download_button")]
    assert "Baixar modelo de planilha" in labels
    # o arquivo só é pedido à API no clique
    assert not [c for c in fake_api.calls if c[1] == "/planning/import/template"]
