"""Importa a planilha do "Dashboard Financeiro" (abas Lançamentos e A_Receber).

A planilha do Google Sheets é baixada em .xlsx (Arquivo > Fazer download > Microsoft
Excel) e cada linha vira um lançamento do planejamento, com as mesmas regras do formulário.
Diferente do formulário, a importação não cria as parcelas seguintes: a planilha já tem
uma linha por parcela.

- Prévia (`dry_run`): lê e confere tudo, sem gravar nada.
- Ou entra tudo, ou nada: se alguma linha tem erro, a importação é recusada.
- Reenviar a planilha não duplica: a linha igual a um lançamento que já está no workspace
  (tipo, data, descrição, pessoa, valor previsto e parcela) é pulada.
- As parcelas da mesma compra (mesmo tipo, descrição, pessoa, valor e total, uma por mês)
  ganham o mesmo `series_id`, como se tivessem sido lançadas juntas pelo formulário.
- Cada importação fica registrada (quando, quem e quantos lançamentos, sem o arquivo) e
  pode ser desfeita: desfazer apaga os lançamentos que ela criou.
"""

import datetime as dt
import io
import math
import re
import unicodedata
import uuid
import warnings
import zipfile
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, cast

from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy import CursorResult, delete, func, select
from sqlalchemy.orm import Session

from app.models.category import Category
from app.models.enums import CategoryKind, PlannedKind, PlannedStatus
from app.models.planned_entry import PlannedEntry
from app.models.planning_import import PlanningImport
from app.schemas.planning import (
    PlannedEntryCreate,
    PlanningImportRead,
    SheetRowError,
    SpreadsheetImportResult,
)
from app.services.errors import InvalidReferenceError, NotFoundError
from app.services.importers.base import parse_amount, parse_date
from app.services.imports import MAX_ERRORS_RETURNED, MAX_FILE_BYTES, MAX_ROWS, FileTooLargeError
from app.services.planning import add_months, month_of

MAX_UNPACKED_BYTES = 30 * 1024 * 1024  # o .xlsx é um zip: limita o tamanho descompactado
MAX_SHEET_ROWS = 20_000  # linhas lidas por aba, contando as vazias
MAX_COLUMNS = 30
NO_DESCRIPTION = "Sem descrição"
CENT = Decimal("0.01")

SheetRows = list[tuple[int, tuple[Any, ...]]]  # (linha no arquivo, valores das células)

ENTRIES_SHEET = "Lançamentos"
RECEIVABLES_SHEET = "A_Receber"
NOT_XLSX = "o arquivo não é uma planilha .xlsx (no Google Sheets: Arquivo > Fazer download)"

# Nomes de coluna aceitos, comparados sem acento, sem "_" e em minúsculas.
ENTRY_COLUMNS = {
    "date": {"data", "vencimento"},
    "kind": {"tipo"},
    "category": {"categoria"},
    "description": {"descricao"},
    "person": {"pessoa"},
    "installment": {"parcela"},
    "expected": {"valor previsto"},
    "actual": {"valor real"},
    "status": {"status"},
    "notes": {"observacoes", "observacao", "obs"},
}
ENTRY_REQUIRED = {
    "date": "Data",
    "kind": "Tipo",
    "description": "Descrição",
    "expected": "Valor Previsto",
}

RECEIVABLE_COLUMNS = {
    "date": {"data"},
    "person": {"pessoa"},
    "description": {"descricao"},
    "amount": {"valor parcela", "valor da parcela", "valor"},
    "current": {"parcela atual"},
    "total": {"parcela total", "total de parcelas"},
    "status": {"status"},
    "expected_date": {"data prevista"},
}
RECEIVABLE_REQUIRED = {
    "date": "Data",
    "person": "Pessoa",
    "description": "Descrição",
    "amount": "Valor Parcela",
}

KINDS = {
    "despesa": PlannedKind.EXPENSE,
    "saida": PlannedKind.EXPENSE,
    "entrada": PlannedKind.INCOME,
    "receita": PlannedKind.INCOME,
}
STATUSES = {
    "": PlannedStatus.PENDING,
    "pendente": PlannedStatus.PENDING,
    "pago": PlannedStatus.PAID,
    "paga": PlannedStatus.PAID,
    "recebido": PlannedStatus.PAID,
    "recebida": PlannedStatus.PAID,
}
FIELD_LABELS = {
    "description": "a descrição",
    "person": "a pessoa",
    "expected_amount": "o valor previsto",
    "actual_amount": "o valor real",
    "installment_current": "a parcela",
    "installment_total": "o total de parcelas",
    "notes": "as observações",
}
RECEIVABLE_LABELS = FIELD_LABELS | {
    "expected_amount": "o valor da parcela",
    "installment_current": "a parcela atual",
    "installment_total": "a parcela total",
}
INSTALLMENT = re.compile(r"(\d{1,4})\s*(?:/|de)\s*(\d{1,4})")
COUNT = re.compile(r"\d{1,4}")


def normalize(text: str) -> str:
    """'A_Receber' -> 'a receber'; 'Descrição' -> 'descricao'."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(plain.replace("_", " ").casefold().split())


class RowError(ValueError):
    """Valor de uma célula que não dá para usar; a mensagem vai para a pessoa."""


@dataclass
class _Table:
    sheet: str  # nome da aba como está no arquivo
    rows: list[tuple[int, dict[str, Any]]]  # (linha no arquivo, campo -> valor da célula)


@dataclass
class _Row:
    sheet: str
    line: int
    data: PlannedEntryCreate
    expected: Decimal
    series_id: str | None = None
    existing: PlannedEntry | None = None  # o lançamento igual que já estava no workspace


# --- leitura do arquivo ------------------------------------------------------------------


def _filled(value: Any) -> bool:
    return value is not None and not (isinstance(value, str) and not value.strip())


def _check_archive(content: bytes) -> None:
    if len(content) > MAX_FILE_BYTES:
        raise FileTooLargeError(f"arquivo maior que {MAX_FILE_BYTES // (1024 * 1024)} MB")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            unpacked = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise InvalidReferenceError(NOT_XLSX) from exc
    # o zip garante que nenhum arquivo descompacta além do tamanho declarado
    if unpacked > MAX_UNPACKED_BYTES:
        raise InvalidReferenceError("a planilha é grande demais depois de descompactada")


def _sheet_rows(worksheet: Any, sheet: str) -> SheetRows:
    """Linhas preenchidas da aba, com o número da linha no arquivo."""
    if (worksheet.max_row or 0) > MAX_SHEET_ROWS:
        raise InvalidReferenceError(f"a aba {sheet} passa de {MAX_SHEET_ROWS} linhas")
    rows = worksheet.iter_rows(
        min_row=1, max_row=MAX_SHEET_ROWS, max_col=MAX_COLUMNS, values_only=True
    )
    return [
        (line, values) for line, values in enumerate(rows, start=1) if any(map(_filled, values))
    ]


def read_workbook(content: bytes) -> dict[str, tuple[str, SheetRows]]:
    """Abas Lançamentos e A_Receber do arquivo: nome normalizado -> (nome, linhas)."""
    _check_archive(content)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # avisos do openpyxl sobre estilos e validações
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            try:
                wanted = {normalize(ENTRIES_SHEET), normalize(RECEIVABLES_SHEET)}
                return {
                    normalize(name): (name, _sheet_rows(workbook[name], name))
                    for name in workbook.sheetnames
                    if normalize(name) in wanted
                }
            finally:
                workbook.close()
    except InvalidReferenceError:
        raise
    except Exception as exc:  # o openpyxl tem muitos jeitos de falhar com um arquivo ruim
        raise InvalidReferenceError(NOT_XLSX) from exc


def _table(
    sheet: str, rows: SheetRows, columns: dict[str, set[str]], required: dict[str, str]
) -> _Table:
    """Usa a primeira linha preenchida como cabeçalho e devolve as outras por campo."""
    if not rows:
        return _Table(sheet, [])
    (_, header), data = rows[0], rows[1:]
    fields: dict[int, str] = {}  # posição da coluna -> campo
    for index, title in enumerate(header):
        name = normalize(str(title)) if _filled(title) else ""
        field = next((f for f, names in columns.items() if name in names), None)
        if field is not None and field not in fields.values():
            fields[index] = field
    missing = [title for field, title in required.items() if field not in fields.values()]
    if missing:
        raise InvalidReferenceError(f"a aba {sheet} não tem a(s) coluna(s): {', '.join(missing)}")
    return _Table(
        sheet,
        [
            (line, {fields[i]: v for i, v in enumerate(values) if i in fields})
            for line, values in data
        ],
    )


# --- valores das células -------------------------------------------------------------------


def _shown(value: Any) -> str:
    return " ".join(str(value).split())


def _text(value: Any) -> str:
    return _shown(value) if _filled(value) else ""


def _date(value: Any, column: str) -> dt.date:
    if isinstance(value, dt.datetime):  # o openpyxl lê as células de data assim
        return value.date()
    if isinstance(value, str) and value.strip():
        try:
            return parse_date(value)
        except ValueError:
            pass
    if not _filled(value):
        raise RowError(f"{column} vazia")
    raise RowError(f"{column} inválida: {_shown(value)!r} (use dd/mm/aaaa)")


def _optional_date(value: Any, column: str) -> dt.date | None:
    return _date(value, column) if _filled(value) else None


def _money(value: Any, column: str) -> Decimal | None:
    """Valor da célula em reais; None quando vazia ou zero (a planilha grava 0 sem valor)."""
    if not _filled(value):
        return None
    try:
        if isinstance(value, bool):
            raise ValueError
        if isinstance(value, int | float):
            if not math.isfinite(value):
                raise ValueError
            amount = Decimal(str(value))
        elif isinstance(value, str):
            amount = parse_amount(value)
        else:
            raise ValueError
        amount = amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except (ValueError, InvalidOperation):
        raise RowError(f"{column} inválido: {_shown(value)!r}") from None
    return None if amount == 0 else amount


def _count(value: Any, column: str) -> int:
    """Número de parcela; vazio vale 1."""
    if not _filled(value):
        return 1
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and COUNT.fullmatch(value.strip()):
        return int(value)
    raise RowError(f"{column} inválida: {_shown(value)!r}")


def _installment(value: Any) -> tuple[int, int]:
    """'3/10' (ou '3 de 10') -> (3, 10); vazio é à vista (1/1)."""
    text = _text(value)
    if not text:
        return 1, 1
    match = INSTALLMENT.fullmatch(text.casefold())
    if match is None:
        raise RowError(f"parcela inválida: {text!r} (use o formato 3/10)")
    return int(match[1]), int(match[2])


def _status(value: Any) -> PlannedStatus:
    status = STATUSES.get(normalize(_text(value)))
    if status is None:
        raise RowError(f"status desconhecido: {_text(value)!r} (use Pendente, Pago ou Recebido)")
    return status


def _explain(error: ValidationError, labels: dict[str, str]) -> str:
    """A primeira regra que a linha quebrou, em português."""
    first = error.errors()[0]
    if first["type"] == "value_error":  # regras do formulário, já em português
        return str(first["ctx"]["error"])
    field = str(first["loc"][0]) if first["loc"] else ""
    label = labels.get(field, field)
    ctx = first.get("ctx", {})
    match first["type"]:
        case "greater_than":
            return f"{label} precisa ser maior que zero"
        case "greater_than_equal":
            return f"{label} precisa ser pelo menos {ctx['ge']}"
        case "less_than_equal":
            return f"{label} pode ser no máximo {ctx['le']}"
        case "string_too_long":
            return f"{label} passa de {ctx['max_length']} caracteres"
        case "decimal_max_digits" | "decimal_whole_digits":
            return f"{label} é grande demais"
    return f"{label}: valor inválido"


# --- uma linha da planilha -> um lançamento --------------------------------------------------


def _entry(
    values: dict[str, Any], categories: dict[tuple[CategoryKind, str], int]
) -> dict[str, Any]:
    """Linha da aba Lançamentos (Despesa ou Entrada)."""
    kind = KINDS.get(normalize(_text(values.get("kind"))))
    if kind is None:
        raise RowError(f"tipo desconhecido: {_text(values.get('kind'))!r} (use Despesa ou Entrada)")
    current, total = _installment(values.get("installment"))
    person = _text(values.get("person"))
    category = _text(values.get("category"))
    wanted = CategoryKind.EXPENSE if kind == PlannedKind.EXPENSE else CategoryKind.INCOME
    return {
        "kind": kind,
        "due_date": _date(values.get("date"), "data"),
        "description": _text(values.get("description")),
        "person": None if normalize(person) in {"", "eu"} else person,  # "Eu" era o padrão
        "category_id": categories.get((wanted, normalize(category))),
        "category": category,
        "expected_amount": _money(values.get("expected"), "valor previsto"),
        "actual_amount": _money(values.get("actual"), "valor real"),
        "status": _status(values.get("status")),
        "installment_current": current,
        "installment_total": total,
        "notes": _text(values.get("notes")) or None,
    }


def _receivable(values: dict[str, Any]) -> dict[str, Any]:
    """Linha da aba A_Receber: uma parcela que outra pessoa vai pagar."""
    amount = _money(values.get("amount"), "valor da parcela")
    if amount is None:
        raise RowError("valor da parcela vazio ou zero")
    return {
        "kind": PlannedKind.RECEIVABLE,
        "due_date": _date(values.get("date"), "data"),
        "description": _text(values.get("description")),
        "person": _text(values.get("person")) or None,
        "expected_amount": amount,
        "status": _status(values.get("status")),
        "installment_current": _count(values.get("current"), "parcela atual"),
        "installment_total": _count(values.get("total"), "parcela total"),
        "expected_date": _optional_date(values.get("expected_date"), "data prevista"),
    }


# --- parcelas e duplicatas -----------------------------------------------------------------


def _same_purchase(row: _Row) -> tuple[Any, ...]:
    data = row.data
    return (data.kind, data.description.casefold(), (data.person or "").casefold(), row.expected)


def _identity(row: _Row) -> tuple[Any, ...]:
    data = row.data
    return (
        *_same_purchase(row),
        data.due_date,
        data.installment_current,
        data.installment_total,
    )


def _entry_identity(entry: PlannedEntry) -> tuple[Any, ...]:
    return (
        entry.kind,
        entry.description.casefold(),
        (entry.person or "").casefold(),
        entry.expected_amount,
        entry.due_date,
        entry.installment_number,
        entry.installment_total,
    )


def _match_existing(db: Session, workspace_id: int, rows: list[_Row]) -> None:
    """Marca as linhas que já estão no workspace (cada lançamento vale para uma linha só)."""
    if not rows:
        return
    first = min(r.data.due_date for r in rows)
    last = max(r.data.due_date for r in rows)
    pool: dict[tuple[Any, ...], list[PlannedEntry]] = defaultdict(list)
    query = select(PlannedEntry).where(
        PlannedEntry.workspace_id == workspace_id, PlannedEntry.due_date.between(first, last)
    )
    for entry in db.scalars(query.order_by(PlannedEntry.id)):
        pool[_entry_identity(entry)].append(entry)
    for row in rows:
        same = pool.get(_identity(row))
        if same:
            row.existing = same.pop(0)


def _follows(previous: _Row, row: _Row) -> bool:
    return row.data.installment_current == previous.data.installment_current + 1 and month_of(
        row.data.due_date
    ) == month_of(add_months(previous.data.due_date, 1))


def _link_series(rows: list[_Row]) -> None:
    """Junta as parcelas de cada compra em sequência (uma por mês) num mesmo `series_id`.

    Se uma das parcelas já estava no workspace, a série dela continua valendo: assim
    "apagar todas as parcelas" pega também as que entraram depois.
    """
    purchases: dict[tuple[Any, ...], list[_Row]] = defaultdict(list)
    for row in rows:
        if row.data.installment_total > 1:
            purchases[(*_same_purchase(row), row.data.installment_total)].append(row)
    for installments in purchases.values():
        chains: list[list[_Row]] = []
        ordered = sorted(installments, key=lambda r: (r.data.due_date, r.data.installment_current))
        for row in ordered:
            chain = next((c for c in chains if _follows(c[-1], row)), None)
            if chain is None:
                chains.append([row])
            else:
                chain.append(row)
        for chain in chains:
            known = [r.existing.series_id for r in chain if r.existing and r.existing.series_id]
            series_id = known[0] if known else str(uuid.uuid4())
            for row in chain:
                row.series_id = series_id


# --- importação ------------------------------------------------------------------------------


def _category_ids(db: Session, workspace_id: int) -> dict[tuple[CategoryKind, str], int]:
    rows = db.execute(
        select(Category.kind, Category.name, Category.id).where(
            Category.workspace_id == workspace_id
        )
    )
    return {(kind, normalize(name)): category_id for kind, name, category_id in rows}


def _people(rows: Iterable[_Row]) -> list[str]:
    names: dict[str, str] = {}
    for row in rows:
        if row.data.person:
            names.setdefault(row.data.person.casefold(), row.data.person)
    return sorted(names.values(), key=str.casefold)


def _total(rows: Iterable[_Row]) -> Decimal:
    return sum((r.expected for r in rows), Decimal("0.00"))


def import_spreadsheet(
    db: Session, workspace_id: int, author_id: int, content: bytes, *, dry_run: bool
) -> SpreadsheetImportResult:
    sheets = read_workbook(content)
    entries = sheets.get(normalize(ENTRIES_SHEET))
    receivables = sheets.get(normalize(RECEIVABLES_SHEET))
    if entries is None and receivables is None:
        raise InvalidReferenceError(
            f"a planilha precisa ter a aba {ENTRIES_SHEET} ou a aba {RECEIVABLES_SHEET}"
        )
    tables = []
    if entries is not None:
        tables.append(("entry", _table(*entries, ENTRY_COLUMNS, ENTRY_REQUIRED)))
    if receivables is not None:
        tables.append(("receivable", _table(*receivables, RECEIVABLE_COLUMNS, RECEIVABLE_REQUIRED)))
    if sum(len(table.rows) for _, table in tables) > MAX_ROWS:
        raise InvalidReferenceError(f"a planilha tem mais de {MAX_ROWS} linhas")

    categories = _category_ids(db, workspace_id)
    rows: list[_Row] = []
    errors: list[SheetRowError] = []
    no_description: list[str] = []
    unknown_categories: dict[str, str] = {}
    for source, table in tables:
        labels = FIELD_LABELS if source == "entry" else RECEIVABLE_LABELS
        for line, values in table.rows:
            try:
                fields = _entry(values, categories) if source == "entry" else _receivable(values)
                category = fields.pop("category", "")
                described = bool(fields["description"])
                if not described:
                    fields["description"] = NO_DESCRIPTION
                data = PlannedEntryCreate.model_validate(fields)
            except RowError as exc:
                errors.append(SheetRowError(sheet=table.sheet, line=line, message=str(exc)))
                continue
            except ValidationError as exc:
                message = _explain(exc, labels)
                errors.append(SheetRowError(sheet=table.sheet, line=line, message=message))
                continue
            if not described:
                no_description.append(f"{table.sheet} {line}")
            if category and data.category_id is None:
                unknown_categories.setdefault(normalize(category), category)
            # o schema exige um dos dois; como no formulário, sem previsto vale o real
            expected = cast(Decimal, data.expected_amount or data.actual_amount)
            rows.append(_Row(table.sheet, line, data, expected))

    _match_existing(db, workspace_id, rows)
    _link_series(rows)
    new = [row for row in rows if row.existing is None]

    if errors and not dry_run:
        first = errors[0]
        raise InvalidReferenceError(
            f"nada foi importado: {len(errors)} linha(s) com erro. "
            f"A primeira: {first.sheet}, linha {first.line}: {first.message}"
        )
    record = None
    if not dry_run and new:
        record = PlanningImport(
            workspace_id=workspace_id,
            created_by_id=author_id,
            entry_count=len(new),
            first_due_date=min(r.data.due_date for r in new),
            last_due_date=max(r.data.due_date for r in new),
        )
        db.add(record)
        db.flush()
        db.add_all(
            PlannedEntry(
                workspace_id=workspace_id,
                created_by_id=author_id,
                import_id=record.id,
                kind=row.data.kind,
                status=row.data.status,
                due_date=row.data.due_date,
                expected_date=row.data.expected_date,
                description=row.data.description,
                person=row.data.person,
                category_id=row.data.category_id,
                expected_amount=row.expected,
                actual_amount=row.data.actual_amount,
                series_id=row.series_id,
                installment_number=row.data.installment_current,
                installment_total=row.data.installment_total,
                notes=row.data.notes,
            )
            for row in new
        )
        db.commit()

    notices = []
    if no_description:
        notices.append(
            f"{len(no_description)} linha(s) sem descrição entraram como "
            f'"{NO_DESCRIPTION}" ({", ".join(no_description[:10])})'
        )
    if unknown_categories:
        names = ", ".join(sorted(unknown_categories.values(), key=str.casefold))
        notices.append(
            "ficaram sem categoria as linhas com categoria que não existe neste workspace "
            f"(para esse tipo de lançamento): {names}"
        )

    by_kind = {kind: [r for r in new if r.data.kind == kind] for kind in PlannedKind}
    return SpreadsheetImportResult(
        dry_run=dry_run,
        import_id=record.id if record is not None else None,
        rows=len(rows),
        new_entries=len(new),
        duplicates=len(rows) - len(new),
        expenses=len(by_kind[PlannedKind.EXPENSE]),
        expenses_total=_total(by_kind[PlannedKind.EXPENSE]),
        incomes=len(by_kind[PlannedKind.INCOME]),
        incomes_total=_total(by_kind[PlannedKind.INCOME]),
        receivables=len(by_kind[PlannedKind.RECEIVABLE]),
        receivables_total=_total(by_kind[PlannedKind.RECEIVABLE]),
        first_due_date=min((r.data.due_date for r in new), default=None),
        last_due_date=max((r.data.due_date for r in new), default=None),
        people=_people(new),
        warnings=notices,
        error_count=len(errors),
        errors=errors[:MAX_ERRORS_RETURNED],
    )


def list_imports(db: Session, workspace_id: int) -> list[PlanningImportRead]:
    """Importações do workspace, da mais recente para a mais antiga."""
    remaining = (
        select(func.count(PlannedEntry.id))
        .where(PlannedEntry.import_id == PlanningImport.id)
        .correlate(PlanningImport)
        .scalar_subquery()
    )
    rows = db.execute(
        select(PlanningImport, remaining)
        .where(PlanningImport.workspace_id == workspace_id)
        .order_by(PlanningImport.created_at.desc(), PlanningImport.id.desc())
    )
    return [
        PlanningImportRead(
            id=record.id,
            created_at=record.created_at,
            created_by_id=record.created_by_id,
            created_by_name=record.created_by_name,
            entry_count=record.entry_count,
            remaining_entries=count,
            first_due_date=record.first_due_date,
            last_due_date=record.last_due_date,
        )
        for record, count in rows
    ]


def undo_import(db: Session, workspace_id: int, import_id: int) -> int:
    """Apaga os lançamentos criados pela importação (mesmo os que já foram editados ou
    marcados como pagos) e o registro dela. Devolve quantos apagou."""
    record = db.scalar(
        select(PlanningImport).where(
            PlanningImport.id == import_id, PlanningImport.workspace_id == workspace_id
        )
    )
    if record is None:
        raise NotFoundError("importação não encontrada")
    result = db.execute(
        delete(PlannedEntry).where(
            PlannedEntry.import_id == record.id, PlannedEntry.workspace_id == workspace_id
        )
    )
    deleted = cast(CursorResult[Any], result).rowcount
    db.delete(record)
    db.commit()
    return int(deleted or 0)
