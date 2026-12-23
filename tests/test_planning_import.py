"""Importação da planilha do Dashboard Financeiro (abas Lançamentos e A_Receber).

As planilhas são montadas aqui com o openpyxl, com dados inventados, do mesmo jeito que o
Google Sheets as baixa em .xlsx: datas como data, valores como número e a parcela como
texto ("3/10").
"""

import datetime as dt
import io
import zipfile
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import WorkspaceRole
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.planning import PlannedEntryCreate
from app.services import imports, planning_import
from app.services import rate_limit as rate_limits

D = dt.datetime  # o openpyxl devolve as células de data como datetime

ENTRY_HEADER = [
    "ID",
    "Data",
    "Tipo",
    "Categoria",
    "Descrição",
    "Pessoa",
    "Parcela",
    "Valor Previsto",
    "Valor Real",
    "Status",
    "Observações",
]
RECEIVABLE_HEADER = [
    "ID",
    "Data",
    "Pessoa",
    "Descrição",
    "Valor Parcela",
    "Parcela Atual",
    "Parcela Total",
    "Status",
    "Data Prevista",
]


def entry(
    date: Any = D(2026, 8, 1),
    kind: Any = "Despesa",
    description: Any = "Conta",
    amount: Any = 10,
    *,
    category: Any = "",
    person: Any = "",
    installment: Any = "",
    actual: Any = 0,
    status: Any = "Pendente",
    notes: Any = "",
) -> list[Any]:
    """Uma linha da aba Lançamentos, na ordem de colunas do Apps Script."""
    return [
        None,
        date,
        kind,
        category,
        description,
        person,
        installment,
        amount,
        actual,
        status,
        notes,
    ]


def receivable(
    date: Any = D(2026, 8, 1),
    person: Any = "Carla",
    description: Any = "Livro",
    amount: Any = 50,
    *,
    current: Any = 1,
    total: Any = 1,
    status: Any = "Pendente",
    expected_date: Any = None,
) -> list[Any]:
    """Uma linha da aba A_Receber, na ordem de colunas do Apps Script."""
    return [None, date, person, description, amount, current, total, status, expected_date]


def save(book: Workbook) -> bytes:
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def xlsx(sheets: dict[str, list[list[Any]]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    return save(book)


def receivables(*rows: list[Any]) -> bytes:
    return xlsx({"A_Receber": [RECEIVABLE_HEADER, *rows]})


def entries(*rows: list[Any]) -> bytes:
    return xlsx({"Lançamentos": [ENTRY_HEADER, *rows]})


def zipped(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


NOTEBOOK = [
    receivable(
        D(2026, 7, 10), "Carla", "Notebook", 250, current=1, total=3, expected_date=D(2026, 7, 15)
    ),
    receivable(D(2026, 8, 10), "Carla", "Notebook", 250, current=2, total=3),
    receivable(D(2026, 9, 10), "Carla", "Notebook", 250, current=3, total=3, status="Recebido"),
]
LOAN = receivable(D(2026, 7, 20), "João", "Empréstimo", 100.5)

Send = Callable[..., Any]  # devolve a resposta do TestClient


@pytest.fixture
def send(client: TestClient, auth_headers: dict[str, str]) -> Send:
    def _send(
        content: bytes, *, dry_run: bool = False, headers: dict[str, str] | None = None
    ) -> Any:
        return client.post(
            "/planning/import",
            params={"dry_run": str(dry_run).lower()},
            files={"file": ("planilha.xlsx", content)},
            headers=headers or auth_headers,
        )

    return _send


def saved(client: TestClient, headers: dict[str, str]) -> list[dict[str, Any]]:
    response = client.get("/planning/entries", headers=headers)
    assert response.status_code == 200
    return list(response.json())


def headers_for(user: User, workspace_id: int | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
    if workspace_id is not None:
        headers["X-Workspace-Id"] = str(workspace_id)
    return headers


# --- prévia e importação ---------------------------------------------------------------


def test_preview_reads_the_sheet_without_saving(
    send: Send, client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = send(receivables(*NOTEBOOK, LOAN), dry_run=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["dry_run"] is True
    assert (body["rows"], body["new_entries"], body["duplicates"]) == (4, 4, 0)
    assert (body["receivables"], body["receivables_total"]) == (4, "850.50")
    assert (body["expenses"], body["incomes"]) == (0, 0)
    assert (body["first_due_date"], body["last_due_date"]) == ("2026-07-10", "2026-09-10")
    assert body["people"] == ["Carla", "João"]
    assert (body["warnings"], body["errors"], body["error_count"]) == ([], [], 0)
    assert saved(client, auth_headers) == []


def test_import_creates_one_entry_per_row(
    send: Send, client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = send(receivables(*NOTEBOOK, LOAN))

    assert response.status_code == 201, response.text
    assert (response.json()["dry_run"], response.json()["new_entries"]) == (False, 4)
    rows = saved(client, auth_headers)
    assert {e["kind"] for e in rows} == {"receivable"}
    assert {e["created_by_name"] for e in rows} == {"Ana Souza"}

    notebook = [e for e in rows if e["description"] == "Notebook"]
    assert [(e["due_date"], e["installment_label"], e["status"]) for e in notebook] == [
        ("2026-07-10", "1/3", "pending"),
        ("2026-08-10", "2/3", "pending"),
        ("2026-09-10", "3/3", "paid"),
    ]
    assert {(e["person"], e["expected_amount"], e["actual_amount"]) for e in notebook} == {
        ("Carla", "250.00", None)
    }
    assert [e["expected_date"] for e in notebook] == ["2026-07-15", None, None]
    # as três parcelas são uma compra só, como se tivessem sido lançadas pelo formulário
    assert notebook[0]["series_id"] is not None
    assert len({e["series_id"] for e in notebook}) == 1
    [loan] = [e for e in rows if e["description"] == "Empréstimo"]
    assert (loan["series_id"], loan["installment_label"], loan["expected_amount"]) == (
        None,
        None,
        "100.50",
    )

    july = client.get("/planning/summary", params={"month": "2026-07"}, headers=auth_headers)
    assert july.json()["receivables_total"] == "350.50"
    assert [(p["person"], p["total"]) for p in july.json()["receivables_by_person"]] == [
        ("Carla", "250.00"),
        ("João", "100.50"),
    ]

    deleted = client.delete(
        f"/planning/entries/{notebook[1]['id']}",
        params={"whole_series": "true"},
        headers=auth_headers,
    )
    assert deleted.status_code == 204
    assert [e["description"] for e in saved(client, auth_headers)] == ["Empréstimo"]


def test_entries_sheet_maps_kind_status_and_category(
    send: Send, client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    content = entries(
        entry(D(2026, 8, 5), "Despesa", "Aluguel", 1500, category="moradia", person="Eu"),
        entry(
            D(2026, 8, 6),
            "Entrada",
            "Freela",
            0,
            category="Outras receitas",
            actual=800,
            status="Pago",
            notes="site da padaria",
        ),
        entry(
            D(2026, 8, 7),
            "Despesa",
            "Curso de inglês",
            300,
            category="Cursos",
            person="Bia",
            installment="2/3",
            actual=310,
            status="Paga",
        ),
        entry(D(2026, 8, 8), "Entrada", "Venda", 50, category="Outros", status=""),
    )

    body = send(content).json()

    assert (body["expenses"], body["expenses_total"]) == (2, "1800.00")
    assert (body["incomes"], body["incomes_total"]) == (2, "850.00")
    rows = {e["description"]: e for e in saved(client, auth_headers)}
    rent, freela, course, sale = (
        rows[n] for n in ("Aluguel", "Freela", "Curso de inglês", "Venda")
    )
    # "Eu" era a pessoa padrão da planilha: quem lançou já fica em created_by
    assert (rent["kind"], rent["person"], rent["category_id"]) == (
        "expense",
        None,
        category_ids["Moradia"],
    )
    assert (rent["status"], rent["actual_amount"]) == ("pending", None)  # 0 é "sem valor real"
    # sem valor previsto vale o real, como no formulário
    assert (freela["kind"], freela["status"], freela["expected_amount"]) == (
        "income",
        "paid",
        "800.00",
    )
    assert (freela["category_id"], freela["notes"]) == (
        category_ids["Outras receitas"],
        "site da padaria",
    )
    assert (course["installment_label"], course["status"], course["person"]) == (
        "2/3",
        "paid",
        "Bia",
    )
    assert (course["actual_amount"], course["category_id"]) == ("310.00", None)
    assert course["series_id"] is not None
    # "Outros" existe, mas é de despesa: numa entrada, fica sem categoria
    assert (sale["status"], sale["category_id"]) == ("pending", None)
    [warning] = body["warnings"]
    assert warning.endswith(": Cursos, Outros")


def test_import_goes_to_the_chosen_workspace(
    send: Send,
    client: TestClient,
    db: Session,
    auth_headers: dict[str, str],
    make_user: Callable[..., User],
) -> None:
    """Num workspace compartilhado, as categorias são as dele e o autor é quem importou."""
    bruno = make_user(email="bruno@example.com", full_name="Bruno Costa")
    casa = client.post("/workspaces", json={"name": "Casa"}, headers=auth_headers).json()["id"]
    db.add(WorkspaceMember(workspace_id=casa, user_id=bruno.id, role=WorkspaceRole.EDITOR))
    db.commit()
    in_casa = headers_for(bruno, casa)
    categories = client.get("/categories", headers=in_casa).json()
    mercado = next(c["id"] for c in categories if c["name"] == "Mercado")

    content = entries(entry(description="Feira", category="Mercado"))
    send(content)  # a mesma planilha no Pessoal da Ana não conta como duplicata na Casa

    response = send(content, headers=in_casa)

    assert response.status_code == 201, response.text
    [feira] = saved(client, {**auth_headers, "X-Workspace-Id": str(casa)})
    assert (feira["category_id"], feira["created_by_name"]) == (mercado, "Bruno Costa")
    assert saved(client, headers_for(bruno)) == []
    assert len(saved(client, auth_headers)) == 1


# --- sem duplicar ------------------------------------------------------------------------


def test_reimporting_skips_what_is_already_there(
    send: Send, client: TestClient, auth_headers: dict[str, str]
) -> None:
    content = receivables(*NOTEBOOK, LOAN)
    send(content)

    again = send(content)

    assert again.status_code == 200
    assert (again.json()["new_entries"], again.json()["duplicates"]) == (0, 4)
    assert (again.json()["receivables"], again.json()["people"]) == (0, [])
    assert len(saved(client, auth_headers)) == 4

    # apagou uma parcela por engano: reimportar traz só ela, na mesma série das outras
    notebook = [e for e in saved(client, auth_headers) if e["description"] == "Notebook"]
    client.delete(f"/planning/entries/{notebook[1]['id']}", headers=auth_headers)
    restored = send(content).json()
    assert (restored["new_entries"], restored["duplicates"]) == (1, 3)
    after = [e for e in saved(client, auth_headers) if e["description"] == "Notebook"]
    assert [e["installment_label"] for e in after] == ["1/3", "2/3", "3/3"]
    assert len({e["series_id"] for e in after}) == 1


def test_identical_rows_count_one_by_one(
    send: Send, client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Dois cafés iguais no mesmo dia são dois lançamentos: um já existir não pula os dois."""
    coffee = entry(D(2026, 8, 3), "Despesa", "Café", 12, status="Pago")
    send(entries(coffee))

    body = send(entries(coffee, coffee)).json()

    assert (body["new_entries"], body["duplicates"]) == (1, 1)
    assert len(saved(client, auth_headers)) == 2
    assert send(entries(coffee, coffee)).json()["new_entries"] == 0


def fones(start: int, installments: range) -> list[list[Any]]:
    """Parcelas de uma compra de 3x de R$ 90, a primeira no mês `start` de 2026."""
    return [
        receivable(D(2026, start + n - 1, 5), "Carla", "Fone", 90, current=n, total=3)
        for n in installments
    ]


@pytest.mark.parametrize(
    ("rows", "series"),
    [
        # a mesma compra feita de novo um mês depois: as parcelas se intercalam
        (
            fones(7, range(1, 4)) + fones(8, range(1, 4)),
            [
                ["2026-07 1/3", "2026-08 2/3", "2026-09 3/3"],
                ["2026-08 1/3", "2026-09 2/3", "2026-10 3/3"],
            ],
        ),
        # faltou a 3ª parcela da primeira compra: a 3ª da segunda não entra no lugar dela
        (
            fones(1, range(1, 3)) + fones(6, range(1, 4)),
            [["2026-01 1/3", "2026-02 2/3"], ["2026-06 1/3", "2026-07 2/3", "2026-08 3/3"]],
        ),
    ],
    ids=["intercaladas", "com-falta"],
)
def test_same_purchase_twice_gets_two_series(
    send: Send,
    client: TestClient,
    auth_headers: dict[str, str],
    rows: list[list[Any]],
    series: list[list[str]],
) -> None:
    send(receivables(*rows))

    by_series: dict[str, list[str]] = defaultdict(list)
    for row in saved(client, auth_headers):
        by_series[row["series_id"]].append(f"{row['due_date'][:7]} {row['installment_label']}")
    assert sorted(by_series.values()) == series


# --- erros ---------------------------------------------------------------------------------

ROW_ERRORS = [
    (
        "Lançamentos",
        entry(kind="Transferência"),
        "tipo desconhecido: 'Transferência' (use Despesa ou Entrada)",
    ),
    ("Lançamentos", entry(date="31/02/2026"), "data inválida: '31/02/2026' (use dd/mm/aaaa)"),
    ("Lançamentos", entry(date=45000), "data inválida: '45000' (use dd/mm/aaaa)"),
    ("Lançamentos", entry(date=None), "data vazia"),
    ("Lançamentos", entry(amount=-10), "o valor previsto precisa ser maior que zero"),
    ("Lançamentos", entry(amount="dez"), "valor previsto inválido: 'dez'"),
    ("Lançamentos", entry(amount=D(2026, 1, 2)), "valor previsto inválido: '2026-01-02 00:00:00'"),
    ("Lançamentos", entry(amount=10**13), "o valor previsto é grande demais"),
    ("Lançamentos", entry(amount=0, actual=0), "informe o valor previsto ou o valor real"),
    (
        "Lançamentos",
        entry(installment="4/3"),
        "a parcela atual não pode ser maior que o total de parcelas",
    ),
    ("Lançamentos", entry(installment="0/3"), "a parcela precisa ser pelo menos 1"),
    ("Lançamentos", entry(installment="3x"), "parcela inválida: '3x' (use o formato 3/10)"),
    (
        "Lançamentos",
        entry(status="Atrasado"),
        "status desconhecido: 'Atrasado' (use Pendente, Pago ou Recebido)",
    ),
    ("Lançamentos", entry(description="x" * 256), "a descrição passa de 255 caracteres"),
    ("A_Receber", receivable(person=""), "valores a receber precisam da pessoa que vai pagar"),
    ("A_Receber", receivable(amount="abc"), "valor da parcela inválido: 'abc'"),
    ("A_Receber", receivable(amount=True), "valor da parcela inválido: 'True'"),
    ("A_Receber", receivable(amount=0), "valor da parcela vazio ou zero"),
    ("A_Receber", receivable(amount=-5), "o valor da parcela precisa ser maior que zero"),
    ("A_Receber", receivable(current="primeira"), "parcela atual inválida: 'primeira'"),
    ("A_Receber", receivable(total=121), "a parcela total pode ser no máximo 120"),
    (
        "A_Receber",
        receivable(expected_date="logo"),
        "data prevista inválida: 'logo' (use dd/mm/aaaa)",
    ),
]


def test_rows_with_errors_block_the_import(
    send: Send, client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sheets: dict[str, list[list[Any]]] = {
        "Lançamentos": [ENTRY_HEADER],
        "A_Receber": [RECEIVABLE_HEADER],
    }
    for sheet, row, _ in ROW_ERRORS:
        sheets[sheet].append(row)
    sheets["Lançamentos"].append(entry(description="Internet"))  # a única linha certa
    content = xlsx(sheets)

    preview = send(content, dry_run=True)

    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert (body["rows"], body["new_entries"], body["error_count"]) == (1, 1, len(ROW_ERRORS))
    assert [(e["sheet"], e["message"]) for e in body["errors"]] == [
        (sheet, message) for sheet, _, message in ROW_ERRORS
    ]
    assert [e["line"] for e in body["errors"][:2]] == [2, 3]  # a linha 1 é o cabeçalho

    # ou entra tudo, ou nada
    response = send(content)
    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"nada foi importado: {len(ROW_ERRORS)} linha(s) com erro. A primeira: "
        "Lançamentos, linha 2: tipo desconhecido: 'Transferência' (use Despesa ou Entrada)"
    )
    assert saved(client, auth_headers) == []

    monkeypatch.setattr(planning_import, "MAX_ERRORS_RETURNED", 2)
    capped = send(content, dry_run=True).json()
    assert (len(capped["errors"]), capped["error_count"]) == (2, len(ROW_ERRORS))


@pytest.mark.parametrize(("value", "expected"), [(None, 1), ("", 1), (3, 3), (3.0, 3), (" 2 ", 2)])
def test_installment_numbers_accept_numbers_and_text(value: Any, expected: int) -> None:
    assert planning_import._count(value, "parcela atual") == expected


@pytest.mark.parametrize("value", [2.5, "1,5", True, D(2026, 1, 1)])
def test_installment_numbers_must_be_whole(value: Any) -> None:
    with pytest.raises(planning_import.RowError):
        planning_import._count(value, "parcela atual")


def test_amounts_round_like_the_spreadsheet() -> None:
    """Meio centavo arredonda para cima, como no Google Sheets (e não para o par)."""
    assert planning_import._money(10.005, "valor") == Decimal("10.01")
    assert planning_import._money(" R$ 0,00 ", "valor") is None
    for value in (float("nan"), float("inf")):
        with pytest.raises(planning_import.RowError):
            planning_import._money(value, "valor")


def test_unexpected_validation_errors_get_a_generic_message() -> None:
    with pytest.raises(ValidationError) as caught:
        PlannedEntryCreate.model_validate(
            {"kind": "outro", "due_date": "2026-08-01", "description": "x", "expected_amount": 1}
        )

    assert planning_import._explain(caught.value, planning_import.FIELD_LABELS) == (
        "kind: valor inválido"
    )


def test_needs_the_known_sheets_and_columns(send: Send) -> None:
    other = send(xlsx({"Resumo": [["Mês", "Total"], ["jan", 10]]}))
    assert other.status_code == 422
    assert other.json()["detail"] == "a planilha precisa ter a aba Lançamentos ou a aba A_Receber"

    no_person = send(xlsx({"A_Receber": [["Data", "Descrição", "Valor"], [D(2026, 8, 1), "x", 1]]}))
    assert no_person.status_code == 422
    assert no_person.json()["detail"] == "a aba A_Receber não tem a(s) coluna(s): Pessoa"

    no_kind = send(xlsx({"Lançamentos": [["Data", "Descrição"], [D(2026, 8, 1), "x"]]}))
    assert no_kind.json()["detail"] == (
        "a aba Lançamentos não tem a(s) coluna(s): Tipo, Valor Previsto"
    )


def test_empty_sheets_import_nothing(send: Send) -> None:
    body = send(xlsx({"Lançamentos": [ENTRY_HEADER], "A_Receber": []})).json()

    assert (body["rows"], body["new_entries"], body["first_due_date"]) == (0, 0, None)


def test_reads_names_and_values_typed_in_different_ways(
    send: Send, client: TestClient, auth_headers: dict[str, str]
) -> None:
    content = xlsx(
        {
            "lancamentos": [
                ["data", "TIPO", "descricao", "valor_previsto", "parcela", "Coluna extra"],
                [],
                ["05/08/2026", "despesa", "  Sofá   novo ", "R$ 1.234,56", "1 de 2", "ignorada"],
                ["2026-09-05", "DESPESA", "Sofá novo", "1234,56", " 2/2 ", None],
            ],
            "A Receber": [
                [
                    "Data",
                    "Pessoa",
                    "Descrição",
                    "Valor da parcela",
                    "Parcela atual",
                    "Parcela total",
                ],
                ["10/08/2026", " Carla ", None, "80", "1", 2.0],
            ],
        }
    )

    body = send(content).json()

    assert body["new_entries"] == 3, body
    rows = saved(client, auth_headers)
    sofa = [e for e in rows if e["kind"] == "expense"]
    assert [
        (e["due_date"], e["description"], e["expected_amount"], e["installment_label"])
        for e in sofa
    ] == [
        ("2026-08-05", "Sofá novo", "1234.56", "1/2"),
        ("2026-09-05", "Sofá novo", "1234.56", "2/2"),
    ]
    assert sofa[0]["series_id"] is not None
    assert sofa[0]["series_id"] == sofa[1]["series_id"]
    [loan] = [e for e in rows if e["kind"] == "receivable"]
    assert (loan["person"], loan["description"], loan["installment_label"]) == (
        "Carla",
        planning_import.NO_DESCRIPTION,
        "1/2",
    )
    assert body["warnings"] == [
        '1 linha(s) sem descrição entraram como "Sem descrição" (A Receber 2)'
    ]


# --- arquivos ruins ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [b"Data;Valor\n01/08/2026;10\n", zipped({"leia-me.txt": b"oi"})],
    ids=["csv", "zip-sem-planilha"],
)
def test_rejects_files_that_are_not_xlsx(send: Send, content: bytes) -> None:
    response = send(content)

    assert response.status_code == 422
    assert response.json()["detail"] == planning_import.NOT_XLSX


def test_rejects_large_files(send: Send) -> None:
    response = send(b"0" * (imports.MAX_FILE_BYTES + 1))

    assert response.status_code == 413


def test_rejects_zip_bombs(send: Send) -> None:
    """Poucos KB que viram mais de 30 MB ao descompactar."""
    content = zipped({"xl/worksheets/sheet1.xml": b"0" * (planning_import.MAX_UNPACKED_BYTES + 1)})
    assert len(content) < 100_000

    response = send(content)

    assert response.status_code == 422
    assert "descompactada" in response.json()["detail"]


def test_rejects_xml_with_entities(send: Send) -> None:
    """Entidades XML são a base do "billion laughs" e não têm uso numa planilha: com o
    defusedxml instalado, o openpyxl recusa o arquivo em vez de expandir o XML."""
    with zipfile.ZipFile(io.BytesIO(receivables(LOAN))) as source:
        files = {name: source.read(name) for name in source.namelist()}
    sheet = "xl/worksheets/sheet1.xml"
    doctype = b'<!DOCTYPE worksheet [<!ENTITY lol "lol">]><worksheet'
    files[sheet] = files[sheet].replace(b"<worksheet", doctype, 1)

    response = send(zipped(files))

    assert response.status_code == 422
    assert response.json()["detail"] == planning_import.NOT_XLSX


def test_limits_the_number_of_rows(send: Send, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(planning_import, "MAX_ROWS", 2)

    response = send(receivables(*NOTEBOOK))

    assert response.status_code == 422
    assert response.json()["detail"] == "a planilha tem mais de 2 linhas"


def test_limits_the_size_of_each_sheet(send: Send, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(planning_import, "MAX_SHEET_ROWS", 5)
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "A_Receber"
    sheet.append(RECEIVABLE_HEADER)
    sheet.append(LOAN)
    sheet.cell(row=7, column=2, value="perdida lá embaixo")

    response = send(save(book))

    assert response.status_code == 422
    assert response.json()["detail"] == "a aba A_Receber passa de 5 linhas"


# --- quem pode -----------------------------------------------------------------------------


def test_public_demo_cannot_import(
    client: TestClient, make_user: Callable[..., User], send: Send
) -> None:
    """Todo visitante vê o demo: a planilha de alguém ali ficaria exposta para todos."""
    demo = make_user(email=get_settings().demo_email, full_name="Usuária Demo")

    for dry_run in (True, False):
        response = send(receivables(LOAN), dry_run=dry_run, headers=headers_for(demo))
        assert response.status_code == 403
        assert "demo" in response.json()["detail"]


def test_import_needs_login(client: TestClient) -> None:
    response = client.post("/planning/import", files={"file": ("p.xlsx", receivables(LOAN))})

    assert response.status_code == 401


def test_import_is_limited_per_user(send: Send, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limits, "IMPORT_PER_USER", rate_limits.Limit("import:user", 2, 3600))
    content = receivables(LOAN)

    assert [send(content, dry_run=True).status_code for _ in range(3)] == [200, 200, 429]


# --- histórico e desfazer --------------------------------------------------------------


def history(client: TestClient, headers: dict[str, str]) -> list[dict[str, Any]]:
    response = client.get("/planning/imports", headers=headers)
    assert response.status_code == 200
    return list(response.json())


def test_each_import_is_recorded(
    send: Send, client: TestClient, auth_headers: dict[str, str]
) -> None:
    first = send(receivables(*NOTEBOOK)).json()["import_id"]
    second = send(receivables(LOAN)).json()["import_id"]

    records = history(client, auth_headers)

    assert [r["id"] for r in records] == [second, first]  # a mais recente primeiro
    notebook = records[1]
    assert (notebook["entry_count"], notebook["remaining_entries"]) == (3, 3)
    assert (notebook["first_due_date"], notebook["last_due_date"]) == ("2026-07-10", "2026-09-10")
    assert notebook["created_by_name"] == "Ana Souza"
    # prévia e reenvio sem nada novo não viram importação
    assert send(receivables(*NOTEBOOK), dry_run=True).json()["import_id"] is None
    assert send(receivables(*NOTEBOOK)).json()["import_id"] is None
    assert len(history(client, auth_headers)) == 2

    # o que foi apagado à mão sai da conta do que o desfazer apagaria
    one = next(e for e in saved(client, auth_headers) if e["description"] == "Notebook")
    client.delete(f"/planning/entries/{one['id']}", headers=auth_headers)
    assert history(client, auth_headers)[1]["remaining_entries"] == 2


def test_undo_removes_only_what_the_import_created(
    send: Send, client: TestClient, auth_headers: dict[str, str]
) -> None:
    manual = {"kind": "expense", "due_date": "2026-08-01", "description": "Aluguel"}
    created = client.post(
        "/planning/entries", json={**manual, "expected_amount": "1500"}, headers=auth_headers
    )
    assert created.status_code == 201
    first = send(receivables(*NOTEBOOK)).json()["import_id"]
    second = send(receivables(LOAN)).json()["import_id"]
    paid = next(e for e in saved(client, auth_headers) if e["description"] == "Notebook")
    client.patch(f"/planning/entries/{paid['id']}", json={"status": "paid"}, headers=auth_headers)

    response = client.delete(f"/planning/imports/{first}", headers=auth_headers)

    assert response.status_code == 200, response.text
    # leva também a parcela marcada como recebida depois da importação
    assert response.json() == {"deleted_entries": 3}
    assert sorted(e["description"] for e in saved(client, auth_headers)) == [
        "Aluguel",
        "Empréstimo",
    ]
    assert [r["id"] for r in history(client, auth_headers)] == [second]
    # desfeita, a planilha entra de novo sem ser vista como duplicata
    assert send(receivables(*NOTEBOOK)).json()["new_entries"] == 3


def test_undo_stays_inside_the_workspace(
    send: Send, client: TestClient, auth_headers: dict[str, str], other_headers: dict[str, str]
) -> None:
    import_id = send(receivables(LOAN)).json()["import_id"]

    assert client.delete(f"/planning/imports/{import_id}", headers=other_headers).status_code == 404
    assert history(client, other_headers) == []
    assert len(saved(client, auth_headers)) == 1
    assert client.delete("/planning/imports/999999", headers=auth_headers).status_code == 404


def test_import_outlives_the_account_of_who_imported(
    send: Send,
    client: TestClient,
    db: Session,
    auth_headers: dict[str, str],
    make_user: Callable[..., User],
) -> None:
    """Quem importou num workspace de outra pessoa e depois excluiu a conta: a importação
    continua no histórico, sem o nome dela, e ainda pode ser desfeita."""
    bruno = make_user(email="bruno@example.com", full_name="Bruno Costa")
    casa = client.post("/workspaces", json={"name": "Casa"}, headers=auth_headers).json()["id"]
    db.add(WorkspaceMember(workspace_id=casa, user_id=bruno.id, role=WorkspaceRole.EDITOR))
    db.commit()
    import_id = send(receivables(LOAN), headers=headers_for(bruno, casa)).json()["import_id"]
    in_casa = {**auth_headers, "X-Workspace-Id": str(casa)}

    assert client.delete("/users/me", headers=headers_for(bruno)).status_code == 204

    [record] = history(client, in_casa)
    assert (record["id"], record["created_by_id"], record["created_by_name"]) == (
        import_id,
        None,
        None,
    )
    assert record["remaining_entries"] == 1
    undone = client.delete(f"/planning/imports/{import_id}", headers=in_casa)
    assert undone.json() == {"deleted_entries": 1}
    assert saved(client, in_casa) == []
