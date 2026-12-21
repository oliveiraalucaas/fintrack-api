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
