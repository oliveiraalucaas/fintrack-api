"""Sugestões de regras a partir das categorizações manuais do usuário.

Se o usuário colocou à mão "PETZ LOJA 12" e "PETZ LOJA 31" em "Pets", e nenhuma regra
cobre esses casos, a API sugere a regra `petz` (palavra inteira) -> "Pets".
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.category import Category
from app.models.category_rule import CategoryRule
from app.models.enums import CategorizedBy, MatchType
from app.models.transaction import Transaction
from app.schemas.category_rule import RuleSuggestion
from app.services.categorization import Categorizer, normalize

MIN_OCCURRENCES = 2
MIN_AGREEMENT = 0.8  # fração das transações do estabelecimento na mesma categoria
MAX_SUGGESTIONS = 20
MAX_EXAMPLES = 3

# Prefixos que os bancos colocam antes do nome do estabelecimento.
_PREFIXES = re.compile(
    r"^(compra no (debito|credito)|pagamento de boleto efetuado|pagamento efetuado|"
    r"pix (enviado|recebido)|transferencia (enviada|recebida)|pagto cartao|"
    r"compra|pagamento|debito automatico)\s*[-:]?\s*"
)
_STOPWORDS = {"de", "do", "da", "dos", "das", "e", "em", "no", "na", "loja", "ltda", "me", "sa"}


def merchant_key(description: str) -> str | None:
    """Palavra que identifica o estabelecimento, ou None se não der para extrair."""
    text = _PREFIXES.sub("", normalize(description))
    tokens: list[str] = re.findall(r"[a-z0-9.]+", text)
    for raw in tokens:
        token = raw.strip(".")
        if len(token) >= 3 and not any(c.isdigit() for c in token) and token not in _STOPWORDS:
            return token
    return None


@dataclass
class _Group:
    categories: Counter[int] = field(default_factory=Counter)
    examples: list[tuple[str, int]] = field(default_factory=list)  # (descrição, categoria)


def suggest_rules(db: Session, workspace_id: int) -> list[RuleSuggestion]:
    rows = db.execute(
        select(Transaction.description, Transaction.amount, Transaction.category_id).where(
            Transaction.workspace_id == workspace_id,
            Transaction.categorized_by == CategorizedBy.MANUAL,
            Transaction.category_id.is_not(None),
        )
    ).all()
    categorizer = Categorizer.for_workspace(db, workspace_id)

    groups: dict[str, _Group] = defaultdict(_Group)
    for description, amount, category_id in rows:
        key = merchant_key(description)
        if key is None or category_id is None:
            continue
        matched = categorizer.match(description, amount)
        if matched is not None and matched.category_id == category_id:
            continue  # uma regra já faria essa categorização
        group = groups[key]
        group.categories[category_id] += 1
        group.examples.append((description, category_id))

    existing = {
        (pattern, match_type)
        for pattern, match_type in db.execute(
            select(CategoryRule.pattern, CategoryRule.match_type).where(
                CategoryRule.workspace_id == workspace_id
            )
        )
    }
    names = dict(
        db.execute(
            select(Category.id, Category.name).where(Category.workspace_id == workspace_id)
        ).all()
    )

    suggestions = []
    for key, group in groups.items():
        category_id, count = group.categories.most_common(1)[0]
        total = sum(group.categories.values())
        if count < MIN_OCCURRENCES or count / total < MIN_AGREEMENT:
            continue
        if (key, MatchType.WORD) in existing:
            continue
        examples = list(dict.fromkeys(d for d, c in group.examples if c == category_id))
        suggestions.append(
            RuleSuggestion(
                pattern=key,
                match_type=MatchType.WORD,
                category_id=category_id,
                category_name=names[category_id],
                occurrences=count,
                examples=examples[:MAX_EXAMPLES],
            )
        )
    suggestions.sort(key=lambda s: (-s.occurrences, s.pattern))
    return suggestions[:MAX_SUGGESTIONS]
