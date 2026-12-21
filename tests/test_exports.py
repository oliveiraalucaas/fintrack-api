import io
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from app.services.exports import _brl

from .test_reports import NOVEMBER, dataset, fixed_today  # noqa: F401  (fixtures compartilhadas)


def export(client: TestClient, headers: dict[str, str], **params: object):  # type: ignore[no-untyped-def]
    return client.get("/reports/export", params=params, headers=headers)


def pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(content)).pages)


@pytest.mark.usefixtures("dataset")
def test_excel_export(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = export(client, auth_headers, format="xlsx", **NOVEMBER)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.headers["content-disposition"] == (
        'attachment; filename="fintrack-relatorio-2026-11-01_2026-11-30.xlsx"'
    )
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["Resumo", "Por categoria", "Mensal", "Transações"]

    summary = {row[0]: row[1] for row in book["Resumo"].iter_rows(min_row=2, values_only=True)}
    assert summary["Receitas (R$)"] == 5212.34
    assert summary["Despesas (R$)"] == 2200.0
    assert summary["Taxa de poupança (%)"] == 57.8

    categories = list(book["Por categoria"].iter_rows(min_row=2, values_only=True))
    assert categories[0] == ("Moradia", 1500.0, 1, 68.2)
    assert book["Por categoria"]["B2"].number_format == "#,##0.00"

    transactions = list(book["Transações"].iter_rows(min_row=2, values_only=True))
    assert len(transactions) == 7
    assert book["Transações"]["A2"].number_format == "dd/mm/yyyy"
    assert transactions[0][1:] == ("Salário", "Salário", "A", 5200.0)
    assert ("Compra X", "Sem categoria") in {(t[1], t[2]) for t in transactions}


@pytest.mark.usefixtures("dataset")
def test_pdf_export(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = export(
        client, auth_headers, format="pdf", start_date="2026-09-01", end_date="2026-11-30"
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    text = pdf_text(response.content)
    assert "01/09/2026 a 30/11/2026" in text
    assert "R$ 15.212,34" in text  # receitas
    assert "R$ 2.620,50" in text  # despesas
    assert "Moradia" in text
    assert "Aluguel" in text
    assert "Receitas (verde) e despesas (vermelho) por mês" in text


@pytest.mark.usefixtures("dataset")
def test_export_respects_account_filter(
    client: TestClient,
    auth_headers: dict[str, str],
    dataset: dict[str, int],  # noqa: F811
) -> None:
    response = export(client, auth_headers, account_id=dataset["B"], **NOVEMBER)

    book = load_workbook(io.BytesIO(response.content))
    transactions = list(book["Transações"].iter_rows(min_row=2, values_only=True))
    assert [t[1] for t in transactions] == ["Mercado B"]


def test_export_with_no_data_defaults_to_current_month(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    pdf = export(client, auth_headers, format="pdf")
    xlsx = export(client, auth_headers)

    assert pdf.status_code == 200
    assert "01/11/2026 a 25/11/2026" in pdf_text(pdf.content)
    assert (
        'filename="fintrack-relatorio-2026-11-01_2026-11-25.xlsx"'
        in xlsx.headers["content-disposition"]
    )


@pytest.mark.usefixtures("dataset")
def test_export_only_includes_own_data(client: TestClient, other_headers: dict[str, str]) -> None:
    response = export(client, other_headers, **NOVEMBER)

    book = load_workbook(io.BytesIO(response.content))
    assert list(book["Transações"].iter_rows(min_row=2, values_only=True)) == []


@pytest.mark.parametrize("params", [{"format": "csv"}, {"format": "pdf", "x": "1"}])
def test_export_invalid_params(
    client: TestClient, auth_headers: dict[str, str], params: dict[str, str]
) -> None:
    assert export(client, auth_headers, **params).status_code == 422


def test_export_requires_auth(client: TestClient) -> None:
    assert client.get("/reports/export").status_code == 401


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("1234.5"), "R$ 1.234,50"),
        (Decimal("-15212.34"), "-R$ 15.212,34"),
        (Decimal("0"), "R$ 0,00"),
        (Decimal("1000000"), "R$ 1.000.000,00"),
    ],
)
def test_brl_format(value: Decimal, expected: str) -> None:
    assert _brl(value) == expected
