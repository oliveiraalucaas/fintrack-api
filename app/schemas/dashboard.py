"""Layout do Painel: quais quadros e números aparecem, e em que ordem."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

DashboardCard = Literal[
    "categories",
    "monthly",
    "budgets",
    "top_expenses",
    "bills",
    "accounts",
    "extra_income",
    "balance",
]
DashboardMetric = Literal[
    "income",
    "expenses",
    "net",
    "savings_rate",
    "month_income",
    "forecast",
    "receivable",
    "extra_income",
]

DEFAULT_CARDS: list[DashboardCard] = ["categories", "monthly", "budgets", "top_expenses"]
DEFAULT_METRICS: list[DashboardMetric] = ["income", "expenses", "net", "savings_rate"]
MAX_METRICS = 6


class DashboardLayout(BaseModel):
    cards: list[DashboardCard] = Field(
        max_length=8, description="Quadros na ordem em que aparecem; vazio esconde todos"
    )
    metrics: list[DashboardMetric] = Field(
        min_length=1, max_length=MAX_METRICS, description="Números do topo, na ordem"
    )

    @field_validator("cards", "metrics")
    @classmethod
    def _no_repeats(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("cada item só pode aparecer uma vez")
        return value


class DashboardLayoutRead(DashboardLayout):
    customized: bool = Field(description="False: é o layout padrão")
