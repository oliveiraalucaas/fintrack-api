import csv
import io
from collections.abc import Callable
from decimal import Decimal

from app.services.importers.base import (
    ImportFormat,
    ParsedRow,
    ParseError,
    ParseResult,
    RowError,
    clean_description,
    parse_amount,
    parse_date,
)

# Nomes de coluna aceitos no CSV genérico (comparados sem acento e em minúsculas).
_GENERIC_COLUMNS = {
    "date": {"date", "data", "data lancamento", "data da transacao"},
    "description": {"description", "descricao", "historico", "title", "titulo", "memo"},
    "amount": {"amount", "valor", "value", "quantia"},
}

_ACCENTS = str.maketrans("áàâãéêíóôõúüçÁÀÂÃÉÊÍÓÔÕÚÜÇ", "aaaaeeiooouucAAAAEEIOOOUUC")


def _normalize_header(name: str) -> str:
    return " ".join(name.strip().lower().translate(_ACCENTS).split())


def _reader(text: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    sample = text[:4096]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        delimiter = ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    numbered = [(i, row) for i, row in enumerate(rows, start=1) if any(c.strip() for c in row)]
    if not numbered:
        raise ParseError("arquivo vazio")
    header = [_normalize_header(c) for c in numbered[0][1]]
    return header, numbered[1:]


def detect_csv_format(text: str) -> ImportFormat:
    header, _ = _reader(text)
    if header[:4] == ["data", "valor", "identificador", "descricao"]:
        return ImportFormat.NUBANK_ACCOUNT_CSV
    if header[:3] == ["date", "title", "amount"]:
        return ImportFormat.NUBANK_CARD_CSV
    return ImportFormat.GENERIC_CSV


def _parse_rows(
    text: str, build: Callable[[dict[str, str]], ParsedRow], required: list[str]
) -> ParseResult:
    """Lê o CSV linha a linha; erro numa linha vira RowError e não interrompe o resto."""
    header, rows = _reader(text)
    missing = [col for col in required if col not in header]
    if missing:
        raise ParseError(f"colunas obrigatórias ausentes: {', '.join(missing)}")
    result = ParseResult()
    for line, values in rows:
        record = dict(zip(header, values, strict=False))
        try:
            result.rows.append(build({**record, "__line__": str(line)}))
        except (ValueError, KeyError) as exc:
            result.errors.append(RowError(line=line, message=str(exc)))
    return result


def parse_nubank_account(text: str) -> ParseResult:
    """Extrato da conta Nubank: Data (dd/mm/aaaa), Valor (com sinal), Identificador, Descrição."""

    def build(r: dict[str, str]) -> ParsedRow:
        return ParsedRow(
            line=int(r["__line__"]),
            date=parse_date(r["data"]),
            description=_required_description(r["descricao"]),
            amount=_non_zero(parse_amount(r["valor"])),
            external_id=r.get("identificador", "").strip() or None,
        )

    return _parse_rows(text, build, ["data", "valor", "descricao"])


def parse_nubank_card(text: str) -> ParseResult:
    """Fatura do cartão Nubank: date, title, amount. Compras vêm positivas e viram despesa."""

    def build(r: dict[str, str]) -> ParsedRow:
        return ParsedRow(
            line=int(r["__line__"]),
            date=parse_date(r["date"]),
            description=_required_description(r["title"]),
            amount=-_non_zero(parse_amount(r["amount"])),
        )

    return _parse_rows(text, build, ["date", "title", "amount"])


def parse_generic(text: str) -> ParseResult:
    """CSV com colunas de data, descrição e valor (nomes em português ou inglês)."""
    header, _ = _reader(text)
    mapping: dict[str, str] = {}
    for target, aliases in _GENERIC_COLUMNS.items():
        found = next((h for h in header if h in aliases), None)
        if found is None:
            raise ParseError(
                f"coluna de '{target}' não encontrada; use um destes nomes: "
                + ", ".join(sorted(aliases))
            )
        mapping[target] = found

    def build(r: dict[str, str]) -> ParsedRow:
        return ParsedRow(
            line=int(r["__line__"]),
            date=parse_date(r[mapping["date"]]),
            description=_required_description(r[mapping["description"]]),
            amount=_non_zero(parse_amount(r[mapping["amount"]])),
        )

    return _parse_rows(text, build, list(mapping.values()))


def _required_description(value: str | None) -> str:
    description = clean_description(value or "")
    if not description:
        raise ValueError("descrição vazia")
    return description


def _non_zero(amount: Decimal) -> Decimal:
    if amount == 0:
        raise ValueError("valor zero")
    return amount
