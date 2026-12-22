"""Planejamento mensal: contas a pagar, entradas previstas e valores a receber.

Porta para a API a lógica do "Dashboard Financeiro" feito em Google Sheets + Apps Script
(abas Lançamentos e A_Receber), com algumas correções descritas em cada função.
"""

import calendar
import datetime as dt
import uuid
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import Select, delete, extract, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.numbers import percentage
from app.models.category import Category
from app.models.enums import CategoryKind, PlannedKind, PlannedStatus
from app.models.planned_entry import PlannedEntry
from app.models.salary import SalarySetting
from app.schemas.planning import (
    MonthBalance,
    PersonTotal,
    PlannedEntryCreate,
    PlannedEntryRead,
    PlannedEntryUpdate,
    PlanningSummary,
    SalaryRead,
    SalaryStatus,
    SalaryUpdate,
)
from app.services import categories
from app.services.budgets import month_bounds
from app.services.errors import InvalidReferenceError, NotFoundError

ZERO = Decimal("0.00")


def add_months(date: dt.date, months: int) -> dt.date:
    """Soma meses mantendo o dia, ou o último dia do mês quando ele não existe.

    O Apps Script usava `setMonth`, que faz 31/01 + 1 mês virar 03/03; aqui vira 28/02
    (ou 29/02), e a parcela continua no mês certo.
    """
    index = date.month - 1 + months
    year, month = date.year + index // 12, index % 12 + 1
    day = min(date.day, calendar.monthrange(year, month)[1])
    return dt.date(year, month, day)


def month_of(date: dt.date) -> str:
    return date.strftime("%Y-%m")


def get_owned(db: Session, user_id: int, entry_id: int) -> PlannedEntry:
    entry = db.scalar(
        select(PlannedEntry).where(PlannedEntry.id == entry_id, PlannedEntry.user_id == user_id)
    )
    if entry is None:
        raise NotFoundError("lançamento não encontrado")
    return entry


def _check_category(db: Session, user_id: int, category_id: int, kind: PlannedKind) -> None:
    try:
        category: Category = categories.get_owned(db, user_id, category_id)
    except NotFoundError as exc:
        raise InvalidReferenceError("category_id não corresponde a uma categoria sua") from exc
    wanted = CategoryKind.EXPENSE if kind == PlannedKind.EXPENSE else CategoryKind.INCOME
    if category.kind != wanted:
        raise InvalidReferenceError("a categoria não combina com o tipo do lançamento")


def create_series(db: Session, user_id: int, data: PlannedEntryCreate) -> list[PlannedEntry]:
    """Cria a parcela atual e as seguintes até a última, uma por mês (addLancamento v5).

    - Todas recebem o valor previsto (ou o real, se o previsto não veio).
    - Valor real e status informados valem só para a parcela atual; as futuras nascem
      pendentes e sem valor real.
    """
    if data.category_id is not None:
        _check_category(db, user_id, data.category_id, data.kind)
    expected = data.expected_amount or data.actual_amount
    if expected is None:  # o schema já recusa; fica aqui para o mypy
        raise InvalidReferenceError("informe o valor previsto ou o valor real")
    count = data.installment_total - data.installment_current + 1
    series_id = str(uuid.uuid4()) if data.installment_total > 1 else None

    entries = []
    for offset in range(count):
        current = offset == 0
        entries.append(
            PlannedEntry(
                user_id=user_id,
                kind=data.kind,
                status=data.status if current else PlannedStatus.PENDING,
                due_date=add_months(data.due_date, offset),
                expected_date=data.expected_date,
                description=data.description,
                person=data.person,
                category_id=data.category_id,
                expected_amount=expected,
                actual_amount=data.actual_amount if current else None,
                series_id=series_id,
                installment_number=data.installment_current + offset,
                installment_total=data.installment_total,
                notes=data.notes,
            )
        )
    db.add_all(entries)
    db.commit()
    for entry in entries:
        db.refresh(entry)
    return entries


def update_entry(db: Session, entry: PlannedEntry, data: PlannedEntryUpdate) -> PlannedEntry:
    changes = data.model_dump(exclude_unset=True)
    for field in ("status", "due_date", "description", "expected_amount", "actual_amount"):
        if changes.get(field) is None:
            changes.pop(field, None)  # null nesses campos não apaga nada
    if changes.get("category_id") is not None:
        _check_category(db, entry.user_id, changes["category_id"], entry.kind)
    if entry.kind == PlannedKind.RECEIVABLE and "person" in changes and not changes["person"]:
        raise InvalidReferenceError("valores a receber precisam da pessoa que vai pagar")
    for field, value in changes.items():
        setattr(entry, field, value)
    db.commit()
    db.refresh(entry)
    return entry


def delete_entry(db: Session, entry: PlannedEntry, *, whole_series: bool) -> int:
    """Apaga o lançamento ou, com `whole_series`, todas as parcelas dele. Devolve quantas."""
    if whole_series and entry.series_id:
        result = db.execute(
            delete(PlannedEntry).where(
                PlannedEntry.user_id == entry.user_id,
                PlannedEntry.series_id == entry.series_id,
            )
        )
        db.commit()
        return int(result.rowcount)  # type: ignore[attr-defined]
    db.delete(entry)
    db.commit()
    return 1


def _base_query(user_id: int) -> Select[PlannedEntry]:
    return select(PlannedEntry).where(PlannedEntry.user_id == user_id)


def list_entries(
    db: Session,
    user_id: int,
    *,
    month: str | None = None,
    kind: PlannedKind | None = None,
    status: PlannedStatus | None = None,
    person: str | None = None,
) -> list[PlannedEntry]:
    query = _base_query(user_id)
    if month:
        start, end = month_bounds(month)
        query = query.where(PlannedEntry.due_date.between(start, end))
    if kind:
        query = query.where(PlannedEntry.kind == kind)
    if status:
        query = query.where(PlannedEntry.status == status)
    if person:
        query = query.where(func.lower(PlannedEntry.person) == person.strip().lower())
    return list(db.scalars(query.order_by(PlannedEntry.due_date, PlannedEntry.id)))


def list_people(db: Session, user_id: int) -> list[str]:
    """Pessoas já usadas nos lançamentos (a lista "Pessoas" da aba Config)."""
    rows = db.scalars(
        select(PlannedEntry.person)
        .where(PlannedEntry.user_id == user_id, PlannedEntry.person.is_not(None))
        .distinct()
    )
    return sorted((p for p in rows if p), key=str.lower)


def _available_months(db: Session, user_id: int) -> list[str]:
    year = extract("year", PlannedEntry.due_date)
    month = extract("month", PlannedEntry.due_date)
    rows = db.execute(
        select(year, month).where(PlannedEntry.user_id == user_id).group_by(year, month)
    )
    return sorted(f"{int(y):04d}-{int(m):02d}" for y, m in rows)


def first_day(month: str) -> dt.date:
    return month_bounds(month)[0]


def _salary_settings(db: Session, user_id: int) -> list[SalarySetting]:
    return list(
        db.scalars(
            select(SalarySetting)
            .where(SalarySetting.user_id == user_id)
            .order_by(SalarySetting.effective_from)
        )
    )


def _salary_in(settings: list[SalarySetting], month: str) -> SalarySetting | None:
    """O registro mais recente que começou até `month` (a lista vem ordenada)."""
    start = first_day(month)
    current = None
    for setting in settings:
        if setting.effective_from > start:
            break
        current = setting
    return current


def _salary_amount(settings: list[SalarySetting], month: str) -> Decimal:
    setting = _salary_in(settings, month)
    return setting.amount if setting is not None else ZERO


def _salary_read(setting: SalarySetting) -> SalaryRead:
    return SalaryRead(
        amount=setting.amount,
        pay_day=setting.pay_day,
        effective_from=month_of(setting.effective_from),
    )


def salary_status(db: Session, user_id: int, month: str) -> SalaryStatus:
    settings = _salary_settings(db, user_id)
    current = _salary_in(settings, month)
    return SalaryStatus(
        month=month,
        current=_salary_read(current) if current is not None and current.amount > 0 else None,
        history=[_salary_read(s) for s in settings],
    )


def set_salary(db: Session, user_id: int, data: SalaryUpdate, default_month: str) -> SalaryStatus:
    """Grava o salário a partir do mês (substitui se já houver valor naquele mês)."""
    month = data.effective_from or default_month
    statement = insert(SalarySetting).values(
        user_id=user_id, effective_from=first_day(month), amount=data.amount, pay_day=data.pay_day
    )
    db.execute(
        statement.on_conflict_do_update(
            constraint="uq_salary_settings_user_month",
            set_={
                "amount": statement.excluded.amount,
                "pay_day": statement.excluded.pay_day,
                "updated_at": func.now(),
            },
        )
    )
    db.commit()
    return salary_status(db, user_id, month)


def effective_amount(entry: PlannedEntry) -> Decimal:
    """Valor real quando houver; senão o previsto (regra "um herda do outro" da planilha)."""
    return entry.actual_amount if entry.actual_amount is not None else entry.expected_amount


def summary(db: Session, user_id: int, month: str) -> PlanningSummary:
    """Mesmas contas do getDashboardData da planilha, para o mês `month` (AAAA-MM)."""
    of_month = list_entries(db, user_id, month=month)
    salaries = _salary_settings(db, user_id)
    salary = _salary_amount(salaries, month)

    total_income = salary
    expenses_total = ZERO
    expenses_expected = ZERO
    expenses_pending = ZERO
    expenses: list[PlannedEntry] = []
    receivables: list[PlannedEntry] = []
    by_person: dict[str, Decimal] = defaultdict(lambda: ZERO)

    for entry in of_month:
        if entry.kind == PlannedKind.INCOME:
            total_income += effective_amount(entry)
        elif entry.kind == PlannedKind.EXPENSE:
            expenses_total += effective_amount(entry)
            expenses_expected += entry.expected_amount
            if entry.status == PlannedStatus.PENDING:
                expenses_pending += effective_amount(entry)
            expenses.append(entry)
        elif entry.status == PlannedStatus.PENDING:  # a receber: só o que não foi pago
            receivables.append(entry)
            by_person[entry.person or "Outro"] += entry.expected_amount

    receivables_total = sum((r.expected_amount for r in receivables), ZERO)
    total_with_receivables = total_income + receivables_total
    expenses.sort(key=lambda e: (-effective_amount(e), e.id))

    return PlanningSummary(
        month=month,
        available_months=_available_months(db, user_id),
        salary=salary,
        total_income=total_income,
        receivables_total=receivables_total,
        total_with_receivables=total_with_receivables,
        expenses_total=expenses_total,
        expenses_expected=expenses_expected,
        expenses_pending=expenses_pending,
        current_balance=total_income - expenses_total,
        forecast_surplus=total_with_receivables - expenses_expected,
        committed_percentage=percentage(expenses_expected, total_with_receivables),
        expenses=[PlannedEntryRead.model_validate(e) for e in expenses],
        receivables=[PlannedEntryRead.model_validate(r) for r in receivables],
        receivables_by_person=[
            PersonTotal(person=p, total=t)
            for p, t in sorted(by_person.items(), key=lambda item: (-item[1], item[0]))
        ],
        balance_evolution=_balance_evolution(db, user_id, salaries),
    )


def _balance_evolution(
    db: Session, user_id: int, salaries: list[SalarySetting]
) -> list[MonthBalance]:
    """Saldo (salário + entradas - despesas) de cada mês com lançamentos."""
    balances: dict[str, Decimal] = defaultdict(lambda: ZERO)
    query = _base_query(user_id).where(
        PlannedEntry.kind.in_([PlannedKind.INCOME, PlannedKind.EXPENSE])
    )
    for entry in db.scalars(query):
        sign = 1 if entry.kind == PlannedKind.INCOME else -1
        balances[month_of(entry.due_date)] += sign * effective_amount(entry)
    return [
        MonthBalance(month=m, balance=balances[m] + _salary_amount(salaries, m))
        for m in sorted(balances)
    ]
