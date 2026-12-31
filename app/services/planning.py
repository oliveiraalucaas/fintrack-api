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
from app.models.enums import CategorizedBy, CategoryKind, PlannedKind, PlannedStatus
from app.models.planned_entry import PlannedEntry
from app.models.salary import SalarySetting
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.planning import (
    MemberSalary,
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
from app.services import categories, transactions
from app.services.budgets import month_bounds
from app.services.categorization import Categorizer, apply_rules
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


def get_owned(db: Session, workspace_id: int, entry_id: int) -> PlannedEntry:
    entry = db.scalar(
        select(PlannedEntry).where(
            PlannedEntry.id == entry_id, PlannedEntry.workspace_id == workspace_id
        )
    )
    if entry is None:
        raise NotFoundError("lançamento não encontrado")
    return entry


def _check_category(db: Session, workspace_id: int, category_id: int, kind: PlannedKind) -> None:
    try:
        category: Category = categories.get_owned(db, workspace_id, category_id)
    except NotFoundError as exc:
        raise InvalidReferenceError("category_id não corresponde a uma categoria sua") from exc
    wanted = CategoryKind.EXPENSE if kind == PlannedKind.EXPENSE else CategoryKind.INCOME
    if category.kind != wanted:
        raise InvalidReferenceError("a categoria não combina com o tipo do lançamento")


def create_series(
    db: Session, workspace_id: int, author_id: int, data: PlannedEntryCreate
) -> list[PlannedEntry]:
    """Cria a parcela atual e as seguintes até a última, uma por mês (addLancamento v5).

    - Todas recebem o valor previsto (ou o real, se o previsto não veio).
    - Valor real e status informados valem só para a parcela atual; as futuras nascem
      pendentes e sem valor real.
    - Com `account_id` (só para o que já foi pago), a parcela atual ganha a transação
      dela nessa conta, já ligada.
    """
    if data.category_id is not None:
        _check_category(db, workspace_id, data.category_id, data.kind)
    if data.account_id is not None:
        transactions.ensure_account(db, workspace_id, data.account_id)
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
                workspace_id=workspace_id,
                created_by_id=author_id,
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
    if data.account_id is not None:
        db.flush()  # a transação aponta para o id da parcela atual
        _pay_from_account(db, workspace_id, author_id, entries[0], data.account_id)
    db.commit()
    for entry in entries:
        db.refresh(entry)
    return entries


def _pay_from_account(
    db: Session, workspace_id: int, author_id: int, entry: PlannedEntry, account_id: int
) -> None:
    """A transação de um lançamento pago na hora, já ligada a ele (mesma data, valor e
    categoria; gasto negativo, receita positiva). A conta já foi conferida."""
    amount = effective_amount(entry)
    transaction = Transaction(
        workspace_id=workspace_id,
        created_by_id=author_id,
        account_id=account_id,
        category_id=entry.category_id,
        date=entry.due_date,
        description=entry.description,
        amount=-amount if entry.kind == PlannedKind.EXPENSE else amount,
        notes=entry.notes,
        planned_entry_id=entry.id,
    )
    if entry.category_id is not None:
        transaction.categorized_by = CategorizedBy.MANUAL
    else:
        apply_rules(transaction, Categorizer.for_workspace(db, workspace_id))
    db.add(transaction)


def update_entry(db: Session, entry: PlannedEntry, data: PlannedEntryUpdate) -> PlannedEntry:
    changes = data.model_dump(exclude_unset=True)
    # voltar para pendente com o valor real vazio desfaz um "paguei" lançado por engano
    undo_paid = changes.get("status") == PlannedStatus.PENDING and (
        "actual_amount" in changes and changes["actual_amount"] is None
    )
    for field in ("status", "due_date", "description", "expected_amount", "actual_amount"):
        if changes.get(field) is None:
            changes.pop(field, None)  # null nesses campos não apaga nada
    if undo_paid:
        changes["actual_amount"] = None
    if changes.get("category_id") is not None:
        _check_category(db, entry.workspace_id, changes["category_id"], entry.kind)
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
                PlannedEntry.workspace_id == entry.workspace_id,
                PlannedEntry.series_id == entry.series_id,
            )
        )
        db.commit()
        return int(result.rowcount)  # type: ignore[attr-defined]
    db.delete(entry)
    db.commit()
    return 1


def _base_query(workspace_id: int) -> Select[PlannedEntry]:
    return select(PlannedEntry).where(PlannedEntry.workspace_id == workspace_id)


def list_entries(
    db: Session,
    workspace_id: int,
    *,
    month: str | None = None,
    kind: PlannedKind | None = None,
    status: PlannedStatus | None = None,
    person: str | None = None,
    created_by: int | None = None,
) -> list[PlannedEntry]:
    query = _base_query(workspace_id)
    if month:
        start, end = month_bounds(month)
        query = query.where(PlannedEntry.due_date.between(start, end))
    if kind:
        query = query.where(PlannedEntry.kind == kind)
    if status:
        query = query.where(PlannedEntry.status == status)
    if created_by is not None:
        query = query.where(PlannedEntry.created_by_id == created_by)
    if person:
        query = query.where(func.lower(PlannedEntry.person) == person.strip().lower())
    return list(db.scalars(query.order_by(PlannedEntry.due_date, PlannedEntry.id)))


def list_people(db: Session, workspace_id: int) -> list[str]:
    """Pessoas já usadas nos lançamentos (a lista "Pessoas" da aba Config)."""
    rows = db.scalars(
        select(PlannedEntry.person)
        .where(PlannedEntry.workspace_id == workspace_id, PlannedEntry.person.is_not(None))
        .distinct()
    )
    return sorted((p for p in rows if p), key=str.lower)


def _available_months(db: Session, workspace_id: int) -> list[str]:
    """Meses com lançamentos ou com transações do extrato."""
    found: set[str] = set()
    for column, where in (
        (PlannedEntry.due_date, PlannedEntry.workspace_id == workspace_id),
        (Transaction.date, Transaction.workspace_id == workspace_id),
    ):
        year, month = extract("year", column), extract("month", column)
        rows = db.execute(select(year, month).where(where).group_by(year, month))
        found.update(f"{int(y):04d}-{int(m):02d}" for y, m in rows)
    return sorted(found)


SALARY_CATEGORY = "Salário"  # categoria padrão das receitas (app/services/categories.py)


def _loose_transactions(
    db: Session, workspace_id: int, salaries: list[SalarySetting], month: str | None = None
) -> list[tuple[dt.date, Decimal]]:
    """Data e valor das transações do extrato que entram no mês como avulsas.

    Ficam de fora as ligadas a um lançamento (contam pelo lançamento, que fica pago com o
    valor delas), as transferências entre as contas da pessoa e o depósito do salário
    (categoria Salário) nos meses com salário fixo, que já soma o salário."""
    salary_category = (
        select(Category.id)
        .where(
            Category.workspace_id == workspace_id,
            Category.kind == CategoryKind.INCOME,
            func.lower(Category.name) == SALARY_CATEGORY.lower(),
        )
        .scalar_subquery()
    )
    query = select(
        Transaction.date,
        Transaction.amount,
        (Transaction.category_id == salary_category).label("is_salary"),
    ).where(
        Transaction.workspace_id == workspace_id,
        Transaction.planned_entry_id.is_(None),
        Transaction.is_transfer.is_(False),  # entre as próprias contas: não muda o mês
    )
    if month:
        query = query.where(Transaction.date.between(*month_bounds(month)))
    return [
        (date, amount)
        for date, amount, is_salary in db.execute(query)
        if not (is_salary and amount > 0 and _salary_amount(salaries, month_of(date)) > 0)
    ]


def _statement_totals(
    db: Session, workspace_id: int, salaries: list[SalarySetting], month: str
) -> tuple[Decimal, Decimal, int]:
    """Receitas e gastos avulsos do extrato no mês (gastos em valor positivo) e quantos são."""
    loose = _loose_transactions(db, workspace_id, salaries, month)
    income = sum((amount for _, amount in loose if amount > 0), ZERO)
    spent = -sum((amount for _, amount in loose if amount < 0), ZERO)
    return income, spent, len(loose)


def first_day(month: str) -> dt.date:
    return month_bounds(month)[0]


def _salary_settings(
    db: Session, workspace_id: int, user_id: int | None = None
) -> list[SalarySetting]:
    """Registros de salário do workspace (ou só de um membro), do mais antigo ao mais novo."""
    query = select(SalarySetting).where(SalarySetting.workspace_id == workspace_id)
    if user_id is not None:
        query = query.where(SalarySetting.user_id == user_id)
    return list(db.scalars(query.order_by(SalarySetting.effective_from, SalarySetting.id)))


def _salary_in(settings: list[SalarySetting], month: str) -> SalarySetting | None:
    """O registro mais recente que começou até `month` (a lista vem ordenada)."""
    start = first_day(month)
    current = None
    for setting in settings:
        if setting.effective_from > start:
            break
        current = setting
    return current


def _salaries_in(settings: list[SalarySetting], month: str) -> list[SalarySetting]:
    """O registro que vale no mês para cada membro (cada um tem o próprio histórico)."""
    by_member: dict[int, list[SalarySetting]] = defaultdict(list)
    for setting in settings:
        by_member[setting.user_id].append(setting)
    current = (_salary_in(member_settings, month) for member_settings in by_member.values())
    return [setting for setting in current if setting is not None and setting.amount > 0]


def _salary_amount(settings: list[SalarySetting], month: str) -> Decimal:
    """Soma do salário que vale no mês, somando o de cada membro."""
    return sum((s.amount for s in _salaries_in(settings, month)), ZERO)


def _salary_by_member(db: Session, settings: list[SalarySetting], month: str) -> list[MemberSalary]:
    current = _salaries_in(settings, month)
    names = dict(
        db.execute(
            select(User.id, User.full_name).where(User.id.in_([s.user_id for s in current]))
        ).all()
    )
    members = [
        MemberSalary(
            user_id=s.user_id, full_name=names[s.user_id], amount=s.amount, pay_day=s.pay_day
        )
        for s in current
    ]
    return sorted(members, key=lambda m: (-m.amount, m.full_name))


def _salary_read(setting: SalarySetting) -> SalaryRead:
    return SalaryRead(
        amount=setting.amount,
        pay_day=setting.pay_day,
        effective_from=month_of(setting.effective_from),
    )


def salary_status(db: Session, workspace_id: int, user_id: int, month: str) -> SalaryStatus:
    """Salário de um membro no workspace."""
    settings = _salary_settings(db, workspace_id, user_id)
    current = _salary_in(settings, month)
    return SalaryStatus(
        month=month,
        current=_salary_read(current) if current is not None and current.amount > 0 else None,
        history=[_salary_read(s) for s in settings],
    )


def set_salary(
    db: Session, workspace_id: int, user_id: int, data: SalaryUpdate, default_month: str
) -> SalaryStatus:
    """Grava o salário a partir do mês (substitui se já houver valor naquele mês)."""
    month = data.effective_from or default_month
    statement = insert(SalarySetting).values(
        workspace_id=workspace_id,
        user_id=user_id,
        effective_from=first_day(month),
        amount=data.amount,
        pay_day=data.pay_day,
    )
    db.execute(
        statement.on_conflict_do_update(
            constraint="uq_salary_settings_member_month",
            set_={
                "amount": statement.excluded.amount,
                "pay_day": statement.excluded.pay_day,
                "updated_at": func.now(),
            },
        )
    )
    db.commit()
    return salary_status(db, workspace_id, user_id, month)


def effective_amount(entry: PlannedEntry) -> Decimal:
    """Valor real quando houver; senão o previsto (regra "um herda do outro" da planilha)."""
    return entry.actual_amount if entry.actual_amount is not None else entry.expected_amount


def summary(db: Session, workspace_id: int, month: str) -> PlanningSummary:
    """Mesmas contas do getDashboardData da planilha, para o mês `month` (AAAA-MM)."""
    of_month = list_entries(db, workspace_id, month=month)
    salaries = _salary_settings(db, workspace_id)
    salary = _salary_amount(salaries, month)

    statement_income, statement_expenses, statement_count = _statement_totals(
        db, workspace_id, salaries, month
    )
    extra_income = ZERO
    expenses_total = ZERO
    expenses_expected = ZERO
    expenses_pending = ZERO
    expenses: list[PlannedEntry] = []
    receivables: list[PlannedEntry] = []
    by_person: dict[str, Decimal] = defaultdict(lambda: ZERO)

    for entry in of_month:
        if entry.kind == PlannedKind.INCOME:
            extra_income += effective_amount(entry)
        elif entry.kind == PlannedKind.EXPENSE:
            expenses_total += effective_amount(entry)
            expenses_expected += entry.expected_amount
            if entry.status == PlannedStatus.PENDING:
                expenses_pending += effective_amount(entry)
            expenses.append(entry)
        elif entry.status == PlannedStatus.PENDING:  # a receber: só o que não foi pago
            receivables.append(entry)
            by_person[entry.person or "Outro"] += entry.expected_amount

    # o extrato já aconteceu: o gasto avulso conta como despesa paga e prevista
    total_income = salary + extra_income + statement_income
    expenses_total += statement_expenses
    expenses_expected += statement_expenses
    receivables_total = sum((r.expected_amount for r in receivables), ZERO)
    total_with_receivables = total_income + receivables_total
    expenses.sort(key=lambda e: (-effective_amount(e), e.id))

    return PlanningSummary(
        month=month,
        available_months=_available_months(db, workspace_id),
        salary=salary,
        salary_by_member=_salary_by_member(db, salaries, month),
        extra_income=extra_income,
        statement_income=statement_income,
        statement_expenses=statement_expenses,
        statement_count=statement_count,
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
        balance_evolution=_balance_evolution(db, workspace_id, salaries),
    )


def _balance_evolution(
    db: Session, workspace_id: int, salaries: list[SalarySetting]
) -> list[MonthBalance]:
    """Saldo (salário + entradas - despesas, com o extrato avulso) de cada mês com movimento."""
    balances: dict[str, Decimal] = defaultdict(lambda: ZERO)
    query = _base_query(workspace_id).where(
        PlannedEntry.kind.in_([PlannedKind.INCOME, PlannedKind.EXPENSE])
    )
    for entry in db.scalars(query):
        sign = 1 if entry.kind == PlannedKind.INCOME else -1
        balances[month_of(entry.due_date)] += sign * effective_amount(entry)
    for date, amount in _loose_transactions(db, workspace_id, salaries):
        balances[month_of(date)] += amount
    return [
        MonthBalance(month=m, balance=balances[m] + _salary_amount(salaries, m))
        for m in sorted(balances)
    ]
