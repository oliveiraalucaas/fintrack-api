import io
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.services import planning_template as template
from app.services.planning_import import ENTRIES_SHEET, RECEIVABLES_SHEET


def download(client: TestClient) -> bytes:
    response = client.get("/planning/import/template")  # sem login
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert template.FILENAME in response.headers["content-disposition"]
    return response.content


def headers_of(sheet: Any) -> list[str]:
    return [c.value for c in next(sheet.iter_rows(min_row=1, max_row=1)) if c.value]


def test_template_has_the_sheets_and_headers_the_import_reads(client: TestClient) -> None:
    workbook = load_workbook(io.BytesIO(download(client)))

    assert workbook.sheetnames == [template.GUIDE_SHEET, ENTRIES_SHEET, RECEIVABLES_SHEET]
    assert headers_of(workbook[ENTRIES_SHEET]) == [c[0] for c in template.ENTRY_COLUMNS]
    assert headers_of(workbook[RECEIVABLES_SHEET]) == [c[0] for c in template.RECEIVABLE_COLUMNS]
    # as abas de dados vêm vazias: só o cabeçalho é importado
    assert workbook[ENTRIES_SHEET].max_row == workbook[RECEIVABLES_SHEET].max_row
    for name in (ENTRIES_SHEET, RECEIVABLES_SHEET):
        assert not any(
            any(c is not None for c in row)
            for row in workbook[name].iter_rows(min_row=2, values_only=True)
        )
    choices = {
        (name, str(rule.sqref)[0], rule.formula1)
        for name in (ENTRIES_SHEET, RECEIVABLES_SHEET)
        for rule in workbook[name].data_validations.dataValidation
    }
    assert choices == {
        (ENTRIES_SHEET, "B", '"Despesa,Entrada"'),
        (ENTRIES_SHEET, "I", '"Pendente,Pago"'),
        (RECEIVABLES_SHEET, "G", '"Pendente,Recebido"'),
    }


def test_empty_template_imports_nothing(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.post(
        "/planning/import",
        params={"dry_run": "true"},
        files={"file": ("modelo.xlsx", download(client))},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert (response.json()["rows"], response.json()["errors"]) == (0, [])


def test_template_filled_with_its_examples_imports_cleanly(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Os exemplos da aba "Como preencher", copiados para as abas, passam no importador."""
    workbook = load_workbook(io.BytesIO(download(client)))
    for name, columns in (
        (ENTRIES_SHEET, template.ENTRY_COLUMNS),
        (RECEIVABLES_SHEET, template.RECEIVABLE_COLUMNS),
    ):
        for row in range(len(columns[0][4])):
            for index, column in enumerate(columns, start=1):
                value = column[4][row]
                workbook[name].cell(row=row + 2, column=index, value=value if value != "" else None)
    buffer = io.BytesIO()
    workbook.save(buffer)

    response = client.post(
        "/planning/import",
        params={"dry_run": "true"},
        files={"file": ("modelo.xlsx", buffer.getvalue())},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["errors"] == []
    assert (body["rows"], body["new_entries"]) == (5, 5)
    assert (body["expenses"], body["incomes"], body["receivables"]) == (2, 1, 2)
    # as categorias do exemplo podem não existir no workspace: só um aviso, sem erro
    assert all("categoria" in w.lower() for w in body["warnings"])
