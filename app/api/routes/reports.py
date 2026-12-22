from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import CurrentWorkspace, DbSession, Today
from app.schemas.report import (
    ByCategoryFilters,
    ByCategoryReport,
    ExportFilters,
    MonthlyReport,
    ReportFilters,
    SummaryReport,
    TopExpensesFilters,
    TopExpensesReport,
)
from app.services import exports, reports

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/summary", response_model=SummaryReport)
def summary(
    filters: Annotated[ReportFilters, Query()], db: DbSession, ws: CurrentWorkspace, today: Today
) -> SummaryReport:
    """Receitas, despesas, saldo e taxa de poupança. Padrão: mês atual."""
    return reports.summary(db, ws.id, filters, today)


@router.get("/by-category", response_model=ByCategoryReport)
def by_category(
    filters: Annotated[ByCategoryFilters, Query()],
    db: DbSession,
    ws: CurrentWorkspace,
    today: Today,
) -> ByCategoryReport:
    """Total por categoria, do maior para o menor, com o % de cada uma. Padrão: mês atual."""
    return reports.by_category(db, ws.id, filters, today)


@router.get("/monthly", response_model=MonthlyReport)
def monthly(
    filters: Annotated[ReportFilters, Query()], db: DbSession, ws: CurrentWorkspace, today: Today
) -> MonthlyReport:
    """Receitas e despesas mês a mês (meses sem movimento aparecem zerados).
    Padrão: últimos 12 meses."""
    return reports.monthly(db, ws.id, filters, today)


@router.get("/top-expenses", response_model=TopExpensesReport)
def top_expenses(
    filters: Annotated[TopExpensesFilters, Query()],
    db: DbSession,
    ws: CurrentWorkspace,
    today: Today,
) -> TopExpensesReport:
    """Maiores despesas do período. Padrão: mês atual."""
    return reports.top_expenses(db, ws.id, filters, today)


@router.get(
    "/export",
    response_class=Response,
    responses={
        200: {
            "content": {XLSX_MEDIA_TYPE: {}, "application/pdf": {}},
            "description": "Arquivo para download",
        }
    },
)
def export(
    filters: Annotated[ExportFilters, Query()],
    db: DbSession,
    ws: CurrentWorkspace,
    today: Today,
) -> Response:
    """Baixa o relatório do período em Excel (`xlsx`: resumo, categorias, mensal e todas
    as transações) ou PDF (resumo, categorias, gráfico mensal e maiores despesas).
    Padrão: mês atual."""
    base = ReportFilters(
        start_date=filters.start_date, end_date=filters.end_date, account_id=filters.account_id
    )
    bundle = exports.build_bundle(db, ws.id, base, today)
    name = f"fintrack-relatorio-{bundle.period.start_date}_{bundle.period.end_date}"
    if filters.format == "xlsx":
        content, media_type = exports.to_excel(bundle), XLSX_MEDIA_TYPE
    else:
        content, media_type = exports.to_pdf(bundle), "application/pdf"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{name}.{filters.format}"'},
    )
