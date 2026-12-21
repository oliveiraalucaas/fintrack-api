import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum


class ImportFormat(StrEnum):
    NUBANK_ACCOUNT_CSV = "nubank_account_csv"
    NUBANK_CARD_CSV = "nubank_card_csv"
    GENERIC_CSV = "generic_csv"
    OFX = "ofx"


@dataclass(frozen=True)
class ParsedRow:
    line: int
    date: date
    description: str
    amount: Decimal
    external_id: str | None = None


@dataclass(frozen=True)
class RowError:
    line: int
    message: str


@dataclass
class ParseResult:
    rows: list[ParsedRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


class ParseError(ValueError):
    """O arquivo inteiro é inválido (formato não reconhecido, sem cabeçalho etc.)."""


_DATE_FORMATS = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y")
_CURRENCY_NOISE = re.compile(r"[R$\s\u00a0]")


def parse_date(value: str) -> date:
    value = value.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"data inválida: {value!r}")


def parse_amount(value: str) -> Decimal:
    """Aceita "1234.56", "-1.234,56", "R$ 10,00", "(10,00)" e "10,00-"."""
    raw = _CURRENCY_NOISE.sub("", value.strip())
    negative = False
    if raw.startswith("(") and raw.endswith(")"):
        raw, negative = raw[1:-1], True
    if raw.endswith("-"):
        raw, negative = raw[:-1], True
    if "," in raw and "." in raw:
        # o separador que aparece por último é o decimal
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif "," in raw:
        raw = raw.replace(",", ".")
    try:
        amount = Decimal(raw)
    except InvalidOperation:
        raise ValueError(f"valor inválido: {value!r}") from None
    if not amount.is_finite():
        raise ValueError(f"valor inválido: {value!r}")
    amount = -amount if negative else amount
    return amount.quantize(Decimal("0.01"))


def clean_description(value: str) -> str:
    return " ".join(value.split())[:255]
