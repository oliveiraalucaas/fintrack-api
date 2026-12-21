from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession, Today
from app.schemas.report import (
    ByCategoryFilters,
    ByCategoryReport,
    MonthlyReport,
    ReportFilters,
    SummaryReport,
    TopExpensesFilters,
    TopExpensesReport,
)
from app.services import reports

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/summary", response_model=SummaryReport)
def summary(
    filters: Annotated[ReportFilters, Query()], db: DbSession, user: CurrentUser, today: Today
) -> SummaryReport:
    """Receitas, despesas, saldo e taxa de poupança. Padrão: mês atual."""
    return reports.summary(db, user.id, filters, today)


@router.get("/by-category", response_model=ByCategoryReport)
def by_category(
    filters: Annotated[ByCategoryFilters, Query()], db: DbSession, user: CurrentUser, today: Today
) -> ByCategoryReport:
    """Total por categoria, do maior para o menor, com o % de cada uma. Padrão: mês atual."""
    return reports.by_category(db, user.id, filters, today)


@router.get("/monthly", response_model=MonthlyReport)
def monthly(
    filters: Annotated[ReportFilters, Query()], db: DbSession, user: CurrentUser, today: Today
) -> MonthlyReport:
    """Receitas e despesas mês a mês (meses sem movimento aparecem zerados).
    Padrão: últimos 12 meses."""
    return reports.monthly(db, user.id, filters, today)


@router.get("/top-expenses", response_model=TopExpensesReport)
def top_expenses(
    filters: Annotated[TopExpensesFilters, Query()],
    db: DbSession,
    user: CurrentUser,
    today: Today,
) -> TopExpensesReport:
    """Maiores despesas do período. Padrão: mês atual."""
    return reports.top_expenses(db, user.id, filters, today)
