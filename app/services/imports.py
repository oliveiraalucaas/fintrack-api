import hashlib
from collections import Counter
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import CursorResult, delete, select
from sqlalchemy.orm import Session

from app.models.statement_import import StatementImport
from app.models.transaction import Transaction
from app.schemas.statement_import import RowErrorRead, StatementImportRead, StatementImportResult
from app.services import accounts
from app.services.categorization import Categorizer, apply_rules
from app.services.errors import InvalidReferenceError, NotFoundError
from app.services.importers import ImportFormat, ParsedRow, ParseError, parse

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
MAX_ERRORS_RETURNED = 50


class FileTooLargeError(InvalidReferenceError):
    status_code = 413


def fingerprint(account_id: int, row: ParsedRow, occurrence: int) -> str:
    """Identidade estável de uma linha do extrato, usada para não importar duas vezes.

    Com identificador do banco (FITID/Identificador), ele basta. Sem ele, usa data, valor e
    descrição, mais o número da ocorrência para manter compras idênticas no mesmo dia.
    """
    if row.external_id:
        key = f"{account_id}|ext|{row.external_id}"
    else:
        description = " ".join(row.description.casefold().split())
        key = f"{account_id}|{row.date.isoformat()}|{row.amount}|{description}|{occurrence}"
    return hashlib.sha256(key.encode()).hexdigest()


def _with_fingerprints(account_id: int, rows: list[ParsedRow]) -> list[tuple[ParsedRow, str]]:
    seen: Counter[tuple[object, ...]] = Counter()
    result = []
    for row in rows:
        identity = (row.date, row.amount, " ".join(row.description.casefold().split()))
        seen[identity] += 1
        result.append((row, fingerprint(account_id, row, seen[identity])))
    return result


def import_statement(
    db: Session,
    workspace_id: int,
    author_id: int,
    account_id: int,
    filename: str,
    content: bytes,
    fmt: ImportFormat | None = None,
) -> StatementImportResult:
    accounts.get_owned_or_invalid(db, workspace_id, account_id)
    if len(content) > MAX_FILE_BYTES:
        raise FileTooLargeError(f"arquivo maior que {MAX_FILE_BYTES // (1024 * 1024)} MB")
    try:
        detected, parsed = parse(content, filename, fmt)
    except ParseError as exc:
        raise InvalidReferenceError(str(exc)) from exc
    if len(parsed.rows) > MAX_ROWS:
        raise InvalidReferenceError(f"o arquivo tem mais de {MAX_ROWS} transações")

    rows = _with_fingerprints(account_id, parsed.rows)
    existing = set(
        db.scalars(
            select(Transaction.fingerprint).where(
                Transaction.account_id == account_id,
                Transaction.fingerprint.in_([fp for _, fp in rows]),
            )
        )
    )

    record = StatementImport(
        workspace_id=workspace_id,
        created_by_id=author_id,
        account_id=account_id,
        filename=filename[:255],
        format=detected.value,
        total_rows=len(parsed.rows) + len(parsed.errors),
        imported_count=0,
        duplicate_count=0,
        error_count=len(parsed.errors),
    )
    db.add(record)
    db.flush()

    categorizer = Categorizer.for_workspace(db, workspace_id)
    new_transactions = []
    for row, fp in rows:
        if fp in existing:
            record.duplicate_count += 1
            continue
        existing.add(fp)  # o mesmo FITID repetido dentro do arquivo também é duplicata
        transaction = Transaction(
            workspace_id=workspace_id,
            created_by_id=author_id,
            account_id=account_id,
            date=row.date,
            description=row.description,
            amount=Decimal(row.amount),
            import_id=record.id,
            fingerprint=fp,
        )
        apply_rules(transaction, categorizer)
        new_transactions.append(transaction)
    record.imported_count = len(new_transactions)
    db.add_all(new_transactions)
    db.commit()
    db.refresh(record)

    return StatementImportResult(
        **StatementImportRead.model_validate(record).model_dump(),
        errors=[
            RowErrorRead(line=e.line, message=e.message)
            for e in parsed.errors[:MAX_ERRORS_RETURNED]
        ],
    )


def list_imports(db: Session, workspace_id: int) -> list[StatementImport]:
    query = (
        select(StatementImport)
        .where(StatementImport.workspace_id == workspace_id)
        .order_by(StatementImport.created_at.desc(), StatementImport.id.desc())
    )
    return list(db.scalars(query))


def undo_import(db: Session, workspace_id: int, import_id: int) -> int:
    """Apaga as transações criadas pela importação e o registro dela. Devolve quantas apagou."""
    record = db.scalar(
        select(StatementImport).where(
            StatementImport.id == import_id, StatementImport.workspace_id == workspace_id
        )
    )
    if record is None:
        raise NotFoundError("importação não encontrada")
    result = db.execute(
        delete(Transaction).where(
            Transaction.import_id == record.id, Transaction.workspace_id == workspace_id
        )
    )
    deleted = cast(CursorResult[Any], result).rowcount
    db.delete(record)
    db.commit()
    return int(deleted or 0)
