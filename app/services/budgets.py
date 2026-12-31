import datetime as dt
from decimal import Decimal
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.numbers import percentage as pct
from app.models.budget import Budget
from app.models.category import Category
from app.models.enums import CategoryKind
from app.models.transaction import Transaction
from app.schemas.budget import BudgetCreate, BudgetStatus, BudgetStatusReport, BudgetUpdate
from app.services import categories
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError

WARNING_THRESHOLD = 80.0


def get_owned(db: Session, workspace_id: int, budget_id: int) -> Budget:
    budget = db.scalar(
        select(Budget).where(Budget.id == budget_id, Budget.workspace_id == workspace_id)
    )
    if budget is None:
        raise NotFoundError("meta não encontrada")
    return budget


def list_budgets(db: Session, workspace_id: int) -> list[Budget]:
    return list(
        db.scalars(select(Budget).where(Budget.workspace_id == workspace_id).order_by(Budget.id))
    )


def create_budget(db: Session, workspace_id: int, data: BudgetCreate) -> Budget:
    try:
        category = categories.get_owned(db, workspace_id, data.category_id)
    except NotFoundError as exc:
        raise InvalidReferenceError("category_id não corresponde a uma categoria sua") from exc
    if category.kind != CategoryKind.EXPENSE:
        raise InvalidReferenceError("metas só podem ser criadas para categorias de despesa")
    budget = Budget(
        workspace_id=workspace_id, category_id=category.id, monthly_limit=data.monthly_limit
    )
    db.add(budget)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("já existe uma meta para essa categoria") from exc
    db.refresh(budget)
    return budget


def update_budget(db: Session, budget: Budget, data: BudgetUpdate) -> Budget:
    budget.monthly_limit = data.monthly_limit
    db.commit()
    db.refresh(budget)
    return budget


def delete_budget(db: Session, budget: Budget) -> None:
    db.delete(budget)
    db.commit()


def month_bounds(month: str) -> tuple[dt.date, dt.date]:
    year, month_number = (int(part) for part in month.split("-"))
    start = dt.date(year, month_number, 1)
    next_month = dt.date(year + month_number // 12, month_number % 12 + 1, 1)
    return start, next_month - dt.timedelta(days=1)


def _status(percentage: float) -> Literal["ok", "warning", "exceeded"]:
    if percentage > 100:
        return "exceeded"
    if percentage >= WARNING_THRESHOLD:
        return "warning"
    return "ok"


def status_report(db: Session, workspace_id: int, month: str) -> BudgetStatusReport:
    start, end = month_bounds(month)
    spent_by_category = (
        select(
            Transaction.category_id.label("category_id"),
            func.sum(-Transaction.amount).label("spent"),
        )
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.amount < 0,
            Transaction.is_transfer.is_(False),
            Transaction.date >= start,
            Transaction.date <= end,
        )
        .group_by(Transaction.category_id)
        .subquery()
    )
    rows = db.execute(
        select(Budget, Category.name, func.coalesce(spent_by_category.c.spent, 0))
        .join(Category, Category.id == Budget.category_id)
        .outerjoin(spent_by_category, spent_by_category.c.category_id == Budget.category_id)
        .where(Budget.workspace_id == workspace_id)
        .order_by(Category.name)
    ).all()

    statuses = []
    for budget, category_name, spent in rows:
        spent = Decimal(spent).quantize(Decimal("0.01"))
        percentage = pct(spent, budget.monthly_limit)
        statuses.append(
            BudgetStatus(
                budget_id=budget.id,
                category_id=budget.category_id,
                category_name=category_name,
                monthly_limit=budget.monthly_limit,
                spent=spent,
                remaining=budget.monthly_limit - spent,
                percentage_used=percentage,
                status=_status(percentage),
            )
        )
    return BudgetStatusReport(
        month=month,
        total_limit=sum((s.monthly_limit for s in statuses), Decimal("0.00")),
        total_spent=sum((s.spent for s in statuses), Decimal("0.00")),
        budgets=statuses,
    )
