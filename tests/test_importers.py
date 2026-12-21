from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.services.importers import ImportFormat, ParseError, detect_format, parse
from app.services.importers.base import parse_amount, parse_date

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1234.56", "1234.56"),
        ("-58.90", "-58.90"),
        ("3.500,00", "3500.00"),
        ("-1.234,5", "-1234.50"),
        ("1,234.56", "1234.56"),
        ("R$ 10,00", "10.00"),
        ("-R$\u00a010,00", "-10.00"),
        ("(25,00)", "-25.00"),
        ("25,00-", "-25.00"),
        ("7", "7.00"),
    ],
)
def test_parse_amount(raw: str, expected: str) -> None:
    assert parse_amount(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", ["", "abc", "NaN", "Infinity", "1,2,3"])
def test_parse_amount_rejects_garbage(raw: str) -> None:
    with pytest.raises(ValueError, match="valor inválido"):
        parse_amount(raw)


@pytest.mark.parametrize(
    "raw", ["05/11/2026", "2026-11-05", "05-11-2026", "05/11/26", " 05/11/2026 "]
)
def test_parse_date(raw: str) -> None:
    assert parse_date(raw) == date(2026, 11, 5)


def test_parse_date_rejects_invalid() -> None:
    with pytest.raises(ValueError, match="data inválida"):
        parse_date("31/02/2026")


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("nubank_conta.csv", ImportFormat.NUBANK_ACCOUNT_CSV),
        ("nubank_cartao.csv", ImportFormat.NUBANK_CARD_CSV),
        ("generico_latin1.csv", ImportFormat.GENERIC_CSV),
        ("extrato.ofx", ImportFormat.OFX),
    ],
)
def test_detect_format(filename: str, expected: ImportFormat) -> None:
    content = (FIXTURES / filename).read_bytes()
    fmt, _ = parse(content, filename)
    assert fmt == expected


def test_detect_ofx_by_content_even_with_other_extension() -> None:
    content = (FIXTURES / "extrato.ofx").read_text()
    assert detect_format("extrato.txt", content) == ImportFormat.OFX


def test_nubank_account() -> None:
    _, result = parse((FIXTURES / "nubank_conta.csv").read_bytes(), "x.csv")

    assert result.errors == []
    assert len(result.rows) == 5
    first = result.rows[0]
    assert first.date == date(2026, 11, 1)
    assert first.amount == Decimal("5000.00")
    assert first.description == "Transferência recebida - ACME LTDA"
    assert first.external_id == "6745a1b2-0001-4c8e-9a10-000000000001"


def test_nubank_card_turns_purchases_into_expenses() -> None:
    _, result = parse((FIXTURES / "nubank_cartao.csv").read_bytes(), "x.csv")

    amounts = [r.amount for r in result.rows]
    assert amounts == [
        Decimal("-235.47"),
        Decimal("-150.00"),
        Decimal("-12.50"),
        Decimal("-12.50"),
        Decimal("410.47"),
    ]


def test_generic_latin1_semicolon_with_row_errors() -> None:
    _, result = parse((FIXTURES / "generico_latin1.csv").read_bytes(), "x.csv")

    assert [r.description for r in result.rows] == ["Farmácia São João", "Salário", "Conta de luz"]
    assert [r.amount for r in result.rows] == [
        Decimal("-45.90"),
        Decimal("3500.00"),
        Decimal("-189.34"),
    ]
    assert [(e.line, e.message.split(":")[0]) for e in result.errors] == [
        (5, "data inválida"),
        (6, "valor inválido"),
    ]


def test_generic_csv_english_headers_and_reordered_columns() -> None:
    content = b"amount,description,date\n-10.00,Coffee,2026-11-03\n"

    _, result = parse(content, "x.csv")

    assert result.rows[0].amount == Decimal("-10.00")
    assert result.rows[0].description == "Coffee"


def test_generic_csv_without_required_columns() -> None:
    with pytest.raises(ParseError, match="coluna de 'amount'"):
        parse(b"data,descricao\n01/11/2026,x\n", "x.csv")


def test_empty_file() -> None:
    with pytest.raises(ParseError, match="vazio"):
        parse(b"\n\n", "x.csv")


@pytest.mark.parametrize(
    ("line", "message"),
    [("01/11/2026,,-10", "descrição vazia"), ("01/11/2026,x,0", "valor zero")],
)
def test_generic_row_level_errors(line: str, message: str) -> None:
    _, result = parse(f"data,descricao,valor\n{line}\n".encode(), "x.csv")

    assert result.rows == []
    assert result.errors[0].message == message


def test_ofx() -> None:
    _, result = parse((FIXTURES / "extrato.ofx").read_bytes(), "extrato.ofx")

    assert result.errors == []
    assert [(r.date, r.amount, r.description, r.external_id) for r in result.rows] == [
        (date(2026, 11, 5), Decimal("4200.00"), "SALARIO EMPRESA EXEMPLO", "202611050001"),
        (date(2026, 11, 8), Decimal("-89.90"), "PAGTO CARTAO SPOTIFY", "202611080001"),
        (date(2026, 11, 12), Decimal("-320.15"), "DROGARIA EXEMPLO", "202611120001"),
    ]


def test_ofx_without_closing_tags_and_bad_rows() -> None:
    content = (
        b"<OFX><BANKTRANLIST>"
        b"<STMTTRN><DTPOSTED>20261101<TRNAMT>-5.00<FITID>a<MEMO>Cafe\n"
        b"<STMTTRN><DTPOSTED>xx<TRNAMT>-5.00<FITID>b<MEMO>Data ruim\n"
        b"<STMTTRN><DTPOSTED>20261102<FITID>c<MEMO>Sem valor\n"
        b"<STMTTRN><DTPOSTED>20261102<TRNAMT>0<FITID>e<MEMO>Zero\n"
        b"<STMTTRN><DTPOSTED>20261103<TRNAMT>-1.00<FITID>d\n"
        b"</BANKTRANLIST></OFX>"
    )

    _, result = parse(content, "x.ofx")

    assert [r.description for r in result.rows] == ["Cafe"]
    assert [e.message.split(":")[0] for e in result.errors] == [
        "DTPOSTED inválido",
        "TRNAMT ausente",
        "valor zero",
        "descrição vazia (MEMO/NAME)",
    ]


@pytest.mark.parametrize(
    ("content", "message"),
    [(b"<html></html>", "tag <OFX>"), (b"<OFX><BANKTRANLIST></BANKTRANLIST></OFX>", "nenhuma")],
)
def test_invalid_ofx(content: bytes, message: str) -> None:
    with pytest.raises(ParseError, match=message):
        parse(content, "x.ofx")


def test_utf8_bom_is_ignored() -> None:
    """Excel e alguns bancos gravam o BOM no início; ele não pode quebrar o cabeçalho."""
    content = b"\xef\xbb\xbf" + (FIXTURES / "nubank_conta.csv").read_bytes()

    fmt, result = parse(content, "x.csv")

    assert fmt == ImportFormat.NUBANK_ACCOUNT_CSV
    assert len(result.rows) == 5
