from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.common import Money

PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
Month = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


class BudgetCreate(BaseModel):
    category_id: int
    monthly_limit: PositiveMoney


class BudgetUpdate(BaseModel):
    monthly_limit: PositiveMoney


class BudgetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    monthly_limit: Money


class BudgetStatus(BaseModel):
    budget_id: int
    category_id: int
    category_name: str
    monthly_limit: Money
    spent: Money
    remaining: Money = Field(description="Negativo quando a meta estourou")
    percentage_used: float
    status: Literal["ok", "warning", "exceeded"] = Field(
        description="warning a partir de 80% da meta; exceeded acima de 100%"
    )


class BudgetStatusReport(BaseModel):
    month: str
    total_limit: Money
    total_spent: Money
    budgets: list[BudgetStatus]
