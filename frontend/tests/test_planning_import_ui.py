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
