import datetime as dt
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import Money


class ReportFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: dt.date | None = Field(None, description="Padrão depende do relatório")
    end_date: dt.date | None = Field(None, description="Padrão: hoje")
    account_id: int | None = Field(None, description="Restringe a uma conta")

    @model_validator(mode="after")
    def _valid_period(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date precisa ser anterior ou igual a end_date")
        if self.start_date and self.end_date and (self.end_date - self.start_date).days > 3660:
            raise ValueError("o período máximo é de 10 anos")
        return self


class ByCategoryFilters(ReportFilters):
    kind: Literal["expense", "income"] = "expense"


class ExportFilters(ReportFilters):
    format: Literal["xlsx", "pdf"] = "xlsx"


class TopExpensesFilters(ReportFilters):
    limit: int = Field(10, ge=1, le=50)


class Period(BaseModel):
    start_date: dt.date
    end_date: dt.date


class SummaryReport(BaseModel):
    period: Period
    income: Money
    expenses: Money = Field(description="Total gasto, em valor positivo")
    net: Money = Field(description="Receitas menos despesas")
    savings_rate: float | None = Field(description="% da receita que sobrou (null sem receita)")
    transaction_count: int
    average_daily_expense: Money


class CategoryTotal(BaseModel):
    category_id: int | None
    category_name: str
    total: Money = Field(description="Valor positivo")
    count: int
    percentage: float


class ByCategoryReport(BaseModel):
    period: Period
    kind: Literal["expense", "income"]
    total: Money
    categories: list[CategoryTotal]


class MonthTotal(BaseModel):
    month: str = Field(examples=["2026-11"])
    income: Money
    expenses: Money
    net: Money


class MonthlyReport(BaseModel):
    period: Period
    months: list[MonthTotal]


class TopExpense(BaseModel):
    id: int
    date: dt.date
    description: str
    amount: Money
    category_name: str | None


class TopExpensesReport(BaseModel):
    period: Period
    items: list[TopExpense]
