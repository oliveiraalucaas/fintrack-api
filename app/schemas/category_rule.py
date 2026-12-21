from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.enums import MatchType

Pattern = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]


class CategoryRuleCreate(BaseModel):
    category_id: int
    pattern: Pattern = Field(description="Texto procurado na descrição (sem diferenciar acentos)")
    match_type: MatchType = MatchType.CONTAINS
    priority: int = Field(0, ge=-100, le=100, description="Maior prioridade é testada antes")


class CategoryRuleUpdate(BaseModel):
    category_id: int | None = None
    pattern: Pattern | None = None
    match_type: MatchType | None = None
    priority: int | None = Field(None, ge=-100, le=100)


class CategoryRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    pattern: str
    match_type: MatchType
    priority: int


class RuleTestRequest(BaseModel):
    description: str = Field(min_length=1, max_length=255)
    amount: Decimal = Field(Decimal("-1"), description="O sinal decide entre despesa e receita")


class RuleTestResult(BaseModel):
    matched: bool
    rule_id: int | None = None
    category_id: int | None = None


class RuleSuggestion(BaseModel):
    """Regra sugerida. Para aceitar, envie pattern, match_type e category_id para POST /rules."""

    pattern: str
    match_type: MatchType
    category_id: int
    category_name: str
    occurrences: int = Field(description="Transações categorizadas à mão que a regra cobriria")
    examples: list[str]
