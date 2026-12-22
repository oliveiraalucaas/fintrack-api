from enum import StrEnum


class AccountType(StrEnum):
    CHECKING = "checking"
    SAVINGS = "savings"
    CREDIT_CARD = "credit_card"
    CASH = "cash"
    INVESTMENT = "investment"


class CategoryKind(StrEnum):
    EXPENSE = "expense"
    INCOME = "income"


class MatchType(StrEnum):
    CONTAINS = "contains"  # o texto aparece em qualquer parte da descrição
    WORD = "word"  # o texto aparece como palavra inteira
    STARTS_WITH = "starts_with"
    EXACT = "exact"


class CategorizedBy(StrEnum):
    MANUAL = "manual"
    RULE = "rule"


class PlannedKind(StrEnum):
    EXPENSE = "expense"  # conta a pagar
    INCOME = "income"  # entrada prevista (salário, freela...)
    RECEIVABLE = "receivable"  # dinheiro que outra pessoa deve a você


class PlannedStatus(StrEnum):
    PENDING = "pending"
    PAID = "paid"  # pago (despesa) ou recebido (entrada / a receber)


class WorkspaceRole(StrEnum):
    """Papéis num workspace, do maior para o menor poder."""

    OWNER = "owner"  # dono: tudo, inclusive excluir o workspace e passar a posse
    ADMIN = "admin"  # gerencia membros e convites
    EDITOR = "editor"  # cria e edita lançamentos, contas, categorias...
    VIEWER = "viewer"  # só lê
