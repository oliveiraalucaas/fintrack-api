from decimal import Decimal

import pytest

from app.models.category_rule import CategoryRule
from app.models.enums import CategoryKind, MatchType
from app.services.categories import DEFAULT_CATEGORIES
from app.services.categorization import Categorizer, CompiledRule, compile_rule, normalize
from app.services.default_rules import DEFAULT_RULES


def rule(
    rule_id: int,
    pattern: str,
    match_type: MatchType = MatchType.CONTAINS,
    kind: CategoryKind = CategoryKind.EXPENSE,
    priority: int = 0,
) -> CompiledRule:
    """Usa o mesmo compile_rule da aplicação, só que sem banco."""
    model = CategoryRule(
        id=rule_id,
        category_id=rule_id * 10,
        pattern=pattern,
        match_type=match_type,
        priority=priority,
    )
    return compile_rule(model, kind)


def test_normalize() -> None:
    assert normalize("  Farmácia   SÃO João ") == "farmacia sao joao"


@pytest.mark.parametrize(
    ("match_type", "description", "expected"),
    [
        (MatchType.CONTAINS, "Compra IFOOD *Restaurante", True),
        (MatchType.CONTAINS, "Pagamento", False),
        (MatchType.WORD, "TIM CELULAR", True),
        (MatchType.WORD, "Timbre Papelaria", False),
        (MatchType.STARTS_WITH, "tim celular", True),
        (MatchType.STARTS_WITH, "conta tim", False),
        (MatchType.EXACT, "tim", True),
        (MatchType.EXACT, "tim celular", False),
    ],
)
def test_match_types(match_type: MatchType, description: str, expected: bool) -> None:
    pattern = "ifood" if match_type == MatchType.CONTAINS else "tim"
    categorizer = Categorizer([rule(1, pattern, match_type)])

    assert (categorizer.match(description, Decimal("-10")) is not None) is expected


def test_matching_ignores_accents_and_case() -> None:
    categorizer = Categorizer([rule(1, "Farmácia")])

    assert categorizer.match("FARMACIA POPULAR", Decimal("-1")) is not None


def test_expense_rule_does_not_apply_to_income_and_vice_versa() -> None:
    categorizer = Categorizer([rule(1, "pix"), rule(2, "pix recebido", kind=CategoryKind.INCOME)])

    income = categorizer.match("PIX RECEBIDO FULANO", Decimal("100"))
    expense = categorizer.match("PIX ENVIADO", Decimal("-100"))

    assert income is not None
    assert income.rule_id == 2
    assert expense is not None
    assert expense.rule_id == 1
    assert Categorizer([rule(1, "pix")]).match("pix", Decimal("5")) is None


def test_longer_pattern_wins_on_same_priority() -> None:
    categorizer = Categorizer([rule(1, "mercado"), rule(2, "mercado livre")])

    matched = categorizer.match("MERCADO LIVRE *LOJA", Decimal("-1"))

    assert matched is not None
    assert matched.rule_id == 2


def test_priority_beats_length() -> None:
    categorizer = Categorizer([rule(1, "mercado", priority=10), rule(2, "mercado livre")])

    matched = categorizer.match("MERCADO LIVRE *LOJA", Decimal("-1"))

    assert matched is not None
    assert matched.rule_id == 1


def test_default_rules_point_to_existing_default_categories() -> None:
    category_names = {name for name, _ in DEFAULT_CATEGORIES}
    assert {name for _, _, name in DEFAULT_RULES} <= category_names
    keys = [(normalize(p), m) for p, m, _ in DEFAULT_RULES]
    assert len(keys) == len(set(keys)), "regras padrão duplicadas"
    assert all(p == normalize(p) for p, _, _ in DEFAULT_RULES), "padrões devem estar normalizados"
