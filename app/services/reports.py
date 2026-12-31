"""Relatórios financeiros calculados com pandas.

Os valores são convertidos para centavos inteiros antes de qualquer conta: assim não há
erro de ponto flutuante e o resultado volta para Decimal com 2 casas.
"""

import datetime as dt
from decimal import Decimal

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.numbers import percentage
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.report import (
    ByCategoryFilters,
    ByCategoryReport,
    CategoryTotal,
    MonthlyReport,
    MonthTotal,
    Period,
    ReportFilters,
    SummaryReport,
    TopExpense,
    TopExpensesFilters,
    TopExpensesReport,
)

UNCATEGORIZED = "Sem categoria"
COLUMNS = ["id", "date", "description", "cents", "category_id", "category_name"]


def _money(cents: int | float) -> Decimal:
    return Decimal(int(cents)).scaleb(-2).quantize(Decimal("0.01"))


def current_month(today: dt.date) -> Period:
    return Period(start_date=today.replace(day=1), end_date=today)


def last_12_months(today: dt.date) -> Period:
    first_of_month = today.replace(day=1)
    year, month = divmod(first_of_month.year * 12 + first_of_month.month - 1 - 11, 12)
    return Period(start_date=dt.date(year, month + 1, 1), end_date=today)


def resolve_period(filters: ReportFilters, default: Period) -> Period:
    end = filters.end_date or default.end_date
    start = filters.start_date or default.start_date
    if start > end:  # só a data final foi informada e ficou antes do início padrão
        start = end.replace(day=1)
    return Period(start_date=start, end_date=end)


def load_frame(
    db: Session, workspace_id: int, period: Period, account_id: int | None
) -> pd.DataFrame:
    query = (
        select(
            Transaction.id,
            Transaction.date,
            Transaction.description,
            Transaction.amount,
            Transaction.category_id,
            Category.name,
        )
        .outerjoin(Category, Category.id == Transaction.category_id)
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.date >= period.start_date,
            Transaction.date <= period.end_date,
            # dinheiro entre as próprias contas não é receita nem despesa
            Transaction.is_transfer.is_(False),
        )
    )
    if account_id is not None:
        query = query.where(Transaction.account_id == account_id)
    rows = [
        (tx_id, date, description, int(amount * 100), category_id, category_name)
        for tx_id, date, description, amount, category_id, category_name in db.execute(query)
    ]
    frame = pd.DataFrame(rows, columns=COLUMNS)
    frame["cents"] = frame["cents"].astype("int64")
    frame["category_id"] = frame["category_id"].astype("Int64")
    return frame


def summary(
    db: Session, workspace_id: int, filters: ReportFilters, today: dt.date
) -> SummaryReport:
    period = resolve_period(filters, current_month(today))
    frame = load_frame(db, workspace_id, period, filters.account_id)
    cents = frame["cents"]
    income = int(cents[cents > 0].sum())
    expenses = -int(cents[cents < 0].sum())
    days = (period.end_date - period.start_date).days + 1
    return SummaryReport(
        period=period,
        income=_money(income),
        expenses=_money(expenses),
        net=_money(income - expenses),
        savings_rate=percentage(income - expenses, income) if income else None,
        transaction_count=len(frame),
        average_daily_expense=_money(round(expenses / days)),
    )


def by_category(
    db: Session, workspace_id: int, filters: ByCategoryFilters, today: dt.date
) -> ByCategoryReport:
    period = resolve_period(filters, current_month(today))
    frame = load_frame(db, workspace_id, period, filters.account_id)
    if filters.kind == "expense":
        frame = frame[frame["cents"] < 0].assign(cents=lambda f: -f["cents"])
    else:
        frame = frame[frame["cents"] > 0]
    frame = frame.assign(category_name=frame["category_name"].fillna(UNCATEGORIZED))

    grouped = (
        frame.groupby(["category_id", "category_name"], dropna=False)
        .agg(total=("cents", "sum"), count=("id", "count"))
        .reset_index()
        .sort_values(["total", "category_name"], ascending=[False, True])
    )
    grand_total = int(grouped["total"].sum())
    categories = [
        CategoryTotal(
            category_id=None if pd.isna(row["category_id"]) else int(row["category_id"]),
            category_name=str(row["category_name"]),
            total=_money(row["total"]),
            count=int(row["count"]),
            percentage=percentage(int(row["total"]), grand_total),
        )
        for row in grouped.to_dict("records")
    ]
    return ByCategoryReport(
        period=period, kind=filters.kind, total=_money(grand_total), categories=categories
    )


def monthly(
    db: Session, workspace_id: int, filters: ReportFilters, today: dt.date
) -> MonthlyReport:
    period = resolve_period(filters, last_12_months(today))
    frame = load_frame(db, workspace_id, period, filters.account_id)
    frame = frame.assign(
        month=pd.to_datetime(frame["date"]).dt.to_period("M"),
        income=frame["cents"].clip(lower=0),
        expenses=(-frame["cents"]).clip(lower=0),
    )
    all_months = pd.period_range(period.start_date, period.end_date, freq="M")
    totals = (
        frame.groupby("month")[["income", "expenses"]]
        .sum()
        .reindex(all_months, fill_value=0)  # meses sem movimento aparecem zerados
    )
    months = [
        MonthTotal(
            month=str(month),
            income=_money(row["income"]),
            expenses=_money(row["expenses"]),
            net=_money(int(row["income"]) - int(row["expenses"])),
        )
        for month, row in zip(totals.index, totals.to_dict("records"), strict=True)
    ]
    return MonthlyReport(period=period, months=months)


def top_expenses(
    db: Session, workspace_id: int, filters: TopExpensesFilters, today: dt.date
) -> TopExpensesReport:
    period = resolve_period(filters, current_month(today))
    frame = load_frame(db, workspace_id, period, filters.account_id)
    expenses = frame[frame["cents"] < 0].sort_values(["cents", "date", "id"]).head(filters.limit)
    items = [
        TopExpense(
            id=int(row["id"]),
            date=row["date"],
            description=str(row["description"]),
            amount=_money(row["cents"]),
            category_name=None if pd.isna(row["category_name"]) else str(row["category_name"]),
        )
        for row in expenses.to_dict("records")
    ]
    return TopExpensesReport(period=period, items=items)
