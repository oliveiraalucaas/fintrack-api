from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.category_rule import CategoryRule
from app.schemas.category_rule import (
    CategoryRuleCreate,
    CategoryRuleUpdate,
    RuleTestRequest,
    RuleTestResult,
)
from app.services import categories
from app.services.categorization import Categorizer, normalize
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError


def get_owned(db: Session, workspace_id: int, rule_id: int) -> CategoryRule:
    rule = db.scalar(
        select(CategoryRule).where(
            CategoryRule.id == rule_id, CategoryRule.workspace_id == workspace_id
        )
    )
    if rule is None:
        raise NotFoundError("regra não encontrada")
    return rule


def list_rules(db: Session, workspace_id: int) -> list[CategoryRule]:
    query = (
        select(CategoryRule)
        .where(CategoryRule.workspace_id == workspace_id)
        .order_by(CategoryRule.priority.desc(), CategoryRule.pattern)
    )
    return list(db.scalars(query))


def _ensure_category(db: Session, workspace_id: int, category_id: int) -> None:
    try:
        categories.get_owned(db, workspace_id, category_id)
    except NotFoundError as exc:
        raise InvalidReferenceError("category_id não corresponde a uma categoria sua") from exc


def _commit_unique(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("já existe uma regra com esse padrão e tipo") from exc


def create_rule(db: Session, workspace_id: int, data: CategoryRuleCreate) -> CategoryRule:
    _ensure_category(db, workspace_id, data.category_id)
    rule = CategoryRule(
        workspace_id=workspace_id,
        category_id=data.category_id,
        pattern=normalize(data.pattern),
        match_type=data.match_type,
        priority=data.priority,
    )
    db.add(rule)
    _commit_unique(db)
    db.refresh(rule)
    return rule


def update_rule(
    db: Session, workspace_id: int, rule: CategoryRule, data: CategoryRuleUpdate
) -> CategoryRule:
    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    if "category_id" in changes:
        _ensure_category(db, workspace_id, changes["category_id"])
    if "pattern" in changes:
        changes["pattern"] = normalize(changes["pattern"])
    for field, value in changes.items():
        setattr(rule, field, value)
    _commit_unique(db)
    db.refresh(rule)
    return rule


def delete_rule(db: Session, rule: CategoryRule) -> None:
    db.delete(rule)
    db.commit()


def preview_match(db: Session, workspace_id: int, request: RuleTestRequest) -> RuleTestResult:
    rule = Categorizer.for_workspace(db, workspace_id).match(request.description, request.amount)
    if rule is None:
        return RuleTestResult(matched=False)
    return RuleTestResult(matched=True, rule_id=rule.rule_id, category_id=rule.category_id)
