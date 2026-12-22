from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentWorkspace, DbSession, EditorWorkspace, Today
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
def list_budgets(db: DbSession, ws: CurrentWorkspace) -> list[BudgetRead]:
    return [BudgetRead.model_validate(b) for b in budgets.list_budgets(db, ws.id)]


@router.post("", response_model=BudgetRead, status_code=status.HTTP_201_CREATED)
def create_budget(data: BudgetCreate, db: DbSession, ws: EditorWorkspace) -> BudgetRead:
    """Cria uma meta mensal de gasto para uma categoria de despesa."""
    return BudgetRead.model_validate(budgets.create_budget(db, ws.id, data))


@router.get("/status", response_model=BudgetStatusReport)
def budget_status(
    db: DbSession,
    ws: CurrentWorkspace,
    today: Today,
    month: Annotated[Month | None, Query(description="AAAA-MM; padrão: mês atual")] = None,
) -> BudgetStatusReport:
    """Quanto já foi gasto de cada meta no mês: `ok`, `warning` (80%+) ou `exceeded`."""
    return budgets.status_report(db, ws.id, month or today.strftime("%Y-%m"))


@router.patch("/{budget_id}", response_model=BudgetRead)
def update_budget(
    budget_id: int, data: BudgetUpdate, db: DbSession, ws: EditorWorkspace
) -> BudgetRead:
    budget = budgets.get_owned(db, ws.id, budget_id)
    return BudgetRead.model_validate(budgets.update_budget(db, budget, data))


@router.delete("/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(budget_id: int, db: DbSession, ws: EditorWorkspace) -> Response:
    budgets.delete_budget(db, budgets.get_owned(db, ws.id, budget_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
