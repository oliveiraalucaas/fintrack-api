"""Exportação dos relatórios em Excel (pandas + openpyxl) e PDF (reportlab)."""

import datetime as dt
import io
from dataclasses import dataclass
from decimal import Decimal

import pandas as pd
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.report import (
    ByCategoryFilters,
    ByCategoryReport,
    MonthlyReport,
    Period,
    ReportFilters,
    SummaryReport,
    TopExpensesFilters,
    TopExpensesReport,
)
from app.services import reports

MAX_TRANSACTION_ROWS = 10_000
TRANSFER = "Transferência entre contas"
GREEN = colors.HexColor("#0f766e")


@dataclass(frozen=True)
class ReportBundle:
    period: Period
    summary: SummaryReport
    by_category: ByCategoryReport
    monthly: MonthlyReport
    top_expenses: TopExpensesReport
    transactions: pd.DataFrame


def build_bundle(
    db: Session, workspace_id: int, filters: ReportFilters, today: dt.date
) -> ReportBundle:
    period = reports.resolve_period(filters, reports.current_month(today))
    fixed = {"start_date": period.start_date, "end_date": period.end_date}
    fixed_filters = ReportFilters(account_id=filters.account_id, **fixed)
    return ReportBundle(
        period=period,
        summary=reports.summary(db, workspace_id, fixed_filters, today),
        by_category=reports.by_category(
            db, workspace_id, ByCategoryFilters(account_id=filters.account_id, **fixed), today
        ),
        monthly=reports.monthly(db, workspace_id, fixed_filters, today),
        top_expenses=reports.top_expenses(
            db, workspace_id, TopExpensesFilters(account_id=filters.account_id, **fixed), today
        ),
        transactions=_transactions_frame(db, workspace_id, period, filters.account_id),
    )


def _transactions_frame(
    db: Session, workspace_id: int, period: Period, account_id: int | None
) -> pd.DataFrame:
    query = (
        select(
            Transaction.date,
            Transaction.description,
            Category.name,
            Account.name,
            Transaction.amount,
            Transaction.is_transfer,
        )
        .join(Account, Account.id == Transaction.account_id)
        .outerjoin(Category, Category.id == Transaction.category_id)
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.date >= period.start_date,
            Transaction.date <= period.end_date,
        )
        .order_by(Transaction.date, Transaction.id)
        .limit(MAX_TRANSACTION_ROWS)
    )
    if account_id is not None:
        query = query.where(Transaction.account_id == account_id)
    rows = [
        (
            date,
            description,
            TRANSFER if is_transfer else category or reports.UNCATEGORIZED,
            account,
            float(amount),
        )
        for date, description, category, account, amount, is_transfer in db.execute(query)
    ]
    return pd.DataFrame(rows, columns=["Data", "Descrição", "Categoria", "Conta", "Valor (R$)"])


def _f(value: Decimal) -> float:
    return float(value)


def _brl(value: Decimal) -> str:
    """1234.5 -> 'R$ 1.234,50'."""
    formatted = f"{abs(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-R$ {formatted}" if value < 0 else f"R$ {formatted}"


def _period_label(period: Period) -> str:
    return f"{period.start_date:%d/%m/%Y} a {period.end_date:%d/%m/%Y}"


# ---------------------------------------------------------------- Excel


def to_excel(bundle: ReportBundle) -> bytes:
    s = bundle.summary
    summary = pd.DataFrame(
        [
            ("Período", _period_label(bundle.period)),
            ("Receitas (R$)", _f(s.income)),
            ("Despesas (R$)", _f(s.expenses)),
            ("Saldo (R$)", _f(s.net)),
            ("Taxa de poupança (%)", s.savings_rate),
            ("Transações", s.transaction_count),
            ("Gasto médio diário (R$)", _f(s.average_daily_expense)),
        ],
        columns=["Indicador", "Valor"],
    )
    categories = pd.DataFrame(
        [
            (c.category_name, _f(c.total), c.count, c.percentage)
            for c in bundle.by_category.categories
        ],
        columns=["Categoria", "Total (R$)", "Transações", "% do total"],
    )
    monthly = pd.DataFrame(
        [(m.month, _f(m.income), _f(m.expenses), _f(m.net)) for m in bundle.monthly.months],
        columns=["Mês", "Receitas (R$)", "Despesas (R$)", "Saldo (R$)"],
    )

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        sheets = {
            "Resumo": summary,
            "Por categoria": categories,
            "Mensal": monthly,
            "Transações": bundle.transactions,
        }
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            for column in sheet.columns:
                width = max(len(str(cell.value or "")) for cell in column) + 2
                sheet.column_dimensions[column[0].column_letter].width = min(width, 60)
                for cell in column[1:]:
                    if isinstance(cell.value, float):
                        cell.number_format = "#,##0.00"
                    elif isinstance(cell.value, dt.date):
                        cell.number_format = "dd/mm/yyyy"
            sheet.freeze_panes = "A2"
    return buffer.getvalue()


# ---------------------------------------------------------------- PDF


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _table(rows: list[list[str]], widths: list[float], numeric_from: int = 1) -> Table:
    """Tabela com cabeçalho verde; colunas a partir de `numeric_from` alinhadas à direita."""
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (numeric_from, 0), (-1, -1), "RIGHT"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def _monthly_chart(monthly: MonthlyReport) -> Drawing:
    drawing = Drawing(17 * cm, 6 * cm)
    chart = VerticalBarChart()
    chart.x, chart.y = 1.2 * cm, 0.8 * cm
    chart.width, chart.height = 15.5 * cm, 4.8 * cm
    chart.data = [
        [_f(m.income) for m in monthly.months],
        [_f(m.expenses) for m in monthly.months],
    ]
    chart.categoryAxis.categoryNames = [m.month for m in monthly.months]
    chart.categoryAxis.labels.fontSize = 7
    chart.valueAxis.labels.fontSize = 7
    chart.valueAxis.valueMin = 0
    chart.valueAxis.labelTextFormat = lambda v: f"{v:,.0f}".replace(",", ".")
    chart.valueAxis.visibleGrid = True
    chart.valueAxis.gridStrokeColor = colors.HexColor("#e2e8f0")
    chart.bars[0].fillColor = GREEN
    chart.bars[1].fillColor = colors.HexColor("#e11d48")
    drawing.add(chart)
    return drawing


def to_pdf(bundle: ReportBundle) -> bytes:
    styles = getSampleStyleSheet()
    s = bundle.summary
    story: list[object] = [
        Paragraph("FinTrack: relatório financeiro", styles["Title"]),
        Paragraph(f"Período: {_period_label(bundle.period)}", styles["Normal"]),
        Spacer(1, 0.4 * cm),
        Paragraph("Resumo", styles["Heading2"]),
        _table(
            [
                ["Indicador", "Valor"],
                ["Receitas", _brl(s.income)],
                ["Despesas", _brl(s.expenses)],
                ["Saldo", _brl(s.net)],
                [
                    "Taxa de poupança",
                    "-" if s.savings_rate is None else f"{s.savings_rate:.1f}%".replace(".", ","),
                ],
                ["Transações", str(s.transaction_count)],
                ["Gasto médio diário", _brl(s.average_daily_expense)],
            ],
            [8 * cm, 6 * cm],
        ),
        Spacer(1, 0.4 * cm),
        Paragraph("Despesas por categoria", styles["Heading2"]),
    ]
    category_rows = [["Categoria", "Total", "Transações", "%"]] + [
        [c.category_name, _brl(c.total), str(c.count), f"{c.percentage:.1f}%".replace(".", ",")]
        for c in bundle.by_category.categories
    ]
    story.append(_table(category_rows, [6 * cm, 4 * cm, 3 * cm, 2.5 * cm]))

    if len(bundle.monthly.months) > 1:
        story += [
            Spacer(1, 0.4 * cm),
            KeepTogether(
                [
                    Paragraph("Receitas (verde) e despesas (vermelho) por mês", styles["Heading2"]),
                    _monthly_chart(bundle.monthly),
                ]
            ),
        ]

    story += [Spacer(1, 0.4 * cm), Paragraph("Maiores despesas", styles["Heading2"])]
    top_rows = [["Data", "Descrição", "Categoria", "Valor"]] + [
        [
            f"{t.date:%d/%m/%Y}",
            _shorten(t.description, 42),
            t.category_name or reports.UNCATEGORIZED,
            _brl(t.amount),
        ]
        for t in bundle.top_expenses.items
    ]
    story.append(_table(top_rows, [2.4 * cm, 7.6 * cm, 3.5 * cm, 3 * cm], numeric_from=3))

    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        title="FinTrack - relatório financeiro",
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
    )
    document.build(story)
    return buffer.getvalue()
