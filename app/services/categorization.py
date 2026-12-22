"""Categorização automática de transações por regras de texto."""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.category import Category
from app.models.category_rule import CategoryRule
from app.models.enums import CategorizedBy, CategoryKind, MatchType
from app.models.transaction import Transaction
from app.services.default_rules import DEFAULT_RULES


def normalize(text: str) -> str:
    """Minúsculas, sem acento e com espaços simples: 'Farmácia  SÃO João' -> 'farmacia sao joao'."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(without_accents.split())


@dataclass(frozen=True)
class CompiledRule:
    rule_id: int
    category_id: int
    category_kind: CategoryKind
    pattern: str
    match_type: MatchType
    priority: int
    regex: re.Pattern[str] | None = None

    def matches(self, normalized_description: str) -> bool:
        match self.match_type:
            case MatchType.CONTAINS:
                return self.pattern in normalized_description
            case MatchType.STARTS_WITH:
                return normalized_description.startswith(self.pattern)
            case MatchType.EXACT:
                return normalized_description == self.pattern
            case MatchType.WORD:
                return (
                    self.regex is not None and self.regex.search(normalized_description) is not None
                )

    def accepts_amount(self, amount: Decimal) -> bool:
        # Categoria de despesa só vale para valores negativos; de receita, para positivos.
        return amount < 0 if self.category_kind == CategoryKind.EXPENSE else amount > 0


def compile_rule(rule: CategoryRule, kind: CategoryKind) -> CompiledRule:
    pattern = normalize(rule.pattern)
    regex = (
        re.compile(rf"(?<!\w){re.escape(pattern)}(?!\w)")
        if rule.match_type == MatchType.WORD
        else None
    )
    return CompiledRule(
        rule_id=rule.id,
        category_id=rule.category_id,
        category_kind=kind,
        pattern=pattern,
        match_type=rule.match_type,
        priority=rule.priority,
        regex=regex,
    )


class Categorizer:
    """Regras de um workspace já compiladas e ordenadas: maior prioridade e padrão mais longo
    primeiro (o mais específico ganha: 'mercado livre' antes de 'mercado')."""

    def __init__(self, rules: list[CompiledRule]) -> None:
        self.rules = sorted(rules, key=lambda r: (-r.priority, -len(r.pattern), r.rule_id))

    @classmethod
    def for_workspace(cls, db: Session, workspace_id: int) -> "Categorizer":
        rows = db.execute(
            select(CategoryRule, Category.kind)
            .join(Category, Category.id == CategoryRule.category_id)
            .where(CategoryRule.workspace_id == workspace_id)
        ).all()
        return cls([compile_rule(rule, kind) for rule, kind in rows])

    def match(self, description: str, amount: Decimal) -> CompiledRule | None:
        normalized = normalize(description)
        for rule in self.rules:
            if rule.accepts_amount(amount) and rule.matches(normalized):
                return rule
        return None


def apply_rules(transaction: Transaction, categorizer: Categorizer) -> bool:
    """Categoriza uma transação que não foi categorizada à mão. Devolve True se mudou."""
    if transaction.categorized_by == CategorizedBy.MANUAL:
        return False
    rule = categorizer.match(transaction.description, transaction.amount)
    new_category = rule.category_id if rule else None
    new_source = CategorizedBy.RULE if rule else None
    if (transaction.category_id, transaction.categorized_by) == (new_category, new_source):
        return False
    transaction.category_id = new_category
    transaction.categorized_by = new_source
    return True


def add_default_rules(db: Session, workspace_id: int) -> None:
    """Cria as regras padrão de um workspace novo (as categorias padrão já precisam existir)."""
    categories = {
        c.name: c.id
        for c in db.scalars(select(Category).where(Category.workspace_id == workspace_id))
    }
    db.add_all(
        CategoryRule(
            workspace_id=workspace_id,
            category_id=categories[name],
            pattern=pattern,
            match_type=match_type,
        )
        for pattern, match_type, name in DEFAULT_RULES
        if name in categories
    )
