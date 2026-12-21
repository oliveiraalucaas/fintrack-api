from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession, Today
from app.schemas.budget import (
    BudgetCreate,
    BudgetRead,
    BudgetStatusReport,
    BudgetUpdate,
    Month,
)
from app.services import budgets

router = APIRouter(prefix="/budgets", tags=["budgets"])


@router.get("", response_model=list[BudgetRead])
def list_budgets(db: DbSession, user: CurrentUser) -> list[BudgetRead]:
    return [BudgetRead.model_validate(b) for b in budgets.list_budgets(db, user.id)]


@router.post("", response_model=BudgetRead, status_code=status.HTTP_201_CREATED)
def create_budget(data: BudgetCreate, db: DbSession, user: CurrentUser) -> BudgetRead:
    """Cria uma meta mensal de gasto para uma categoria de despesa."""
    return BudgetRead.model_validate(budgets.create_budget(db, user.id, data))


@router.get("/status", response_model=BudgetStatusReport)
def budget_status(
    db: DbSession,
    user: CurrentUser,
    today: Today,
    month: Annotated[Month | None, Query(description="AAAA-MM; padrão: mês atual")] = None,
) -> BudgetStatusReport:
    """Quanto já foi gasto de cada meta no mês: `ok`, `warning` (80%+) ou `exceeded`."""
    return budgets.status_report(db, user.id, month or today.strftime("%Y-%m"))


@router.patch("/{budget_id}", response_model=BudgetRead)
def update_budget(
    budget_id: int, data: BudgetUpdate, db: DbSession, user: CurrentUser
) -> BudgetRead:
    budget = budgets.get_owned(db, user.id, budget_id)
    return BudgetRead.model_validate(budgets.update_budget(db, budget, data))


@router.delete("/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(budget_id: int, db: DbSession, user: CurrentUser) -> Response:
    budgets.delete_budget(db, budgets.get_owned(db, user.id, budget_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
