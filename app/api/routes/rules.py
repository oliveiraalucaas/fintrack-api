from fastapi import APIRouter, Response, status

from app.api.deps import CurrentWorkspace, DbSession, EditorWorkspace
from app.schemas.category_rule import (
    CategoryRuleCreate,
    CategoryRuleRead,
    CategoryRuleUpdate,
    RuleSuggestion,
    RuleTestRequest,
    RuleTestResult,
)
from app.services import category_rules, rule_suggestions

router = APIRouter(prefix="/rules", tags=["rules"])


@router.get("", response_model=list[CategoryRuleRead])
def list_rules(db: DbSession, ws: CurrentWorkspace) -> list[CategoryRuleRead]:
    """Regras de categorização do usuário (todo usuário novo já ganha regras padrão)."""
    return [CategoryRuleRead.model_validate(r) for r in category_rules.list_rules(db, ws.id)]


@router.post("", response_model=CategoryRuleRead, status_code=status.HTTP_201_CREATED)
def create_rule(data: CategoryRuleCreate, db: DbSession, ws: EditorWorkspace) -> CategoryRuleRead:
    """Cria uma regra. Para aplicá-la às transações antigas, chame
    `POST /transactions/recategorize`."""
    return CategoryRuleRead.model_validate(category_rules.create_rule(db, ws.id, data))


@router.post("/test", response_model=RuleTestResult)
def test_rules(data: RuleTestRequest, db: DbSession, ws: CurrentWorkspace) -> RuleTestResult:
    """Mostra qual regra (e categoria) seria aplicada a uma descrição, sem gravar nada."""
    return category_rules.preview_match(db, ws.id, data)


@router.get("/suggestions", response_model=list[RuleSuggestion])
def suggest_rules(db: DbSession, ws: CurrentWorkspace) -> list[RuleSuggestion]:
    """Sugere regras a partir das suas categorizações manuais.

    Um estabelecimento que você categorizou à mão 2+ vezes na mesma categoria, e que
    nenhuma regra atual cobre, vira sugestão. Para aceitar, envie `pattern`, `match_type`
    e `category_id` para `POST /rules` e depois chame `POST /transactions/recategorize`.
    """
    return rule_suggestions.suggest_rules(db, ws.id)


@router.patch("/{rule_id}", response_model=CategoryRuleRead)
def update_rule(
    rule_id: int, data: CategoryRuleUpdate, db: DbSession, ws: EditorWorkspace
) -> CategoryRuleRead:
    rule = category_rules.get_owned(db, ws.id, rule_id)
    return CategoryRuleRead.model_validate(category_rules.update_rule(db, ws.id, rule, data))


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: int, db: DbSession, ws: EditorWorkspace) -> Response:
    category_rules.delete_rule(db, category_rules.get_owned(db, ws.id, rule_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
