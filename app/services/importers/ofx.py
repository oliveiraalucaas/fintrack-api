"""Leitor de OFX (versões 1.x em SGML e 2.x em XML) só com a biblioteca padrão.

Lê apenas o que a importação precisa de cada <STMTTRN>: data, valor, FITID e descrição.
"""

import datetime as dt
import re

from app.services.importers.base import (
    ParsedRow,
    ParseError,
    ParseResult,
    RowError,
    clean_description,
    parse_amount,
)

_TRANSACTION = re.compile(
    r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|(?=</BANKTRANLIST>))", re.S | re.I
)
_DATE = re.compile(r"^(\d{4})(\d{2})(\d{2})")


def _tag(block: str, name: str) -> str | None:
    # SGML não fecha as tags: o valor vai até o próximo "<" ou fim de linha.
    match = re.search(rf"<{name}>([^<\r\n]*)", block, re.I)
    if match is None:
        return None
    value = match.group(1).strip()
    return value or None


def parse_ofx(text: str) -> ParseResult:
    if "<OFX>" not in text.upper():
        raise ParseError("arquivo OFX inválido: tag <OFX> não encontrada")
    result = ParseResult()
    for index, match in enumerate(_TRANSACTION.finditer(text), start=1):
        block = match.group(1)
        try:
            raw_date = _tag(block, "DTPOSTED")
            date_match = _DATE.match(raw_date or "")
            if date_match is None:
                raise ValueError(f"DTPOSTED inválido: {raw_date!r}")
            year, month, day = (int(g) for g in date_match.groups())
            posted = dt.date(year, month, day)

            raw_amount = _tag(block, "TRNAMT")
            if raw_amount is None:
                raise ValueError("TRNAMT ausente")
            amount = parse_amount(raw_amount)
            if amount == 0:
                raise ValueError("valor zero")

            description = clean_description(_tag(block, "MEMO") or _tag(block, "NAME") or "")
            if not description:
                raise ValueError("descrição vazia (MEMO/NAME)")
        except ValueError as exc:
            result.errors.append(RowError(line=index, message=str(exc)))
            continue
        result.rows.append(
            ParsedRow(
                line=index,
                date=posted,
                description=description,
                amount=amount,
                external_id=_tag(block, "FITID"),
            )
        )
    if not result.rows and not result.errors:
        raise ParseError("nenhuma transação (<STMTTRN>) encontrada no OFX")
    return result
