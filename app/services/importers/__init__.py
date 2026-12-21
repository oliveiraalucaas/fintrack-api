from app.services.importers.base import (
    ImportFormat,
    ParsedRow,
    ParseError,
    ParseResult,
    RowError,
)
from app.services.importers.csv_parsers import (
    detect_csv_format,
    parse_generic,
    parse_nubank_account,
    parse_nubank_card,
)
from app.services.importers.ofx import parse_ofx

PARSERS = {
    ImportFormat.NUBANK_ACCOUNT_CSV: parse_nubank_account,
    ImportFormat.NUBANK_CARD_CSV: parse_nubank_card,
    ImportFormat.GENERIC_CSV: parse_generic,
    ImportFormat.OFX: parse_ofx,
}


def decode(content: bytes) -> str:
    """Bancos brasileiros ainda exportam em Latin-1; tenta UTF-8 primeiro."""
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("latin-1")


def detect_format(filename: str, text: str) -> ImportFormat:
    if filename.lower().endswith(".ofx") or "<OFX>" in text[:2048].upper():
        return ImportFormat.OFX
    return detect_csv_format(text)


def parse(
    content: bytes, filename: str, fmt: ImportFormat | None = None
) -> tuple[ImportFormat, ParseResult]:
    text = decode(content)
    fmt = fmt or detect_format(filename, text)
    return fmt, PARSERS[fmt](text)


__all__ = [
    "ImportFormat",
    "ParseError",
    "ParseResult",
    "ParsedRow",
    "RowError",
    "detect_format",
    "parse",
]
