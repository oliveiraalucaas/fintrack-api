from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.category import Category
from app.models.enums import CategorizedBy, PlannedKind, PlannedStatus
from app.models.planned_entry import PlannedEntry
from app.models.transaction import Transaction
from app.schemas.transaction import (
    RecategorizeRequest,
    RecategorizeResult,
    TransactionCreate,
    TransactionFilters,
    TransactionUpdate,
)
from app.services.categorization import Categorizer, apply_rules
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError


def get_owned(db: Session, workspace_id: int, transaction_id: int) -> Transaction:
    transaction = db.scalar(
        select(Transaction).where(
            Transaction.id == transaction_id, Transaction.workspace_id == workspace_id
        )
    )
    if transaction is None:
        raise NotFoundError("transação não encontrada")
    return transaction


def ensure_account(db: Session, workspace_id: int, account_id: int) -> None:
    exists = db.scalar(
        select(Account.id).where(Account.id == account_id, Account.workspace_id == workspace_id)
    )
    if exists is None:
        raise InvalidReferenceError("account_id não corresponde a uma conta sua")


def _ensure_category(db: Session, workspace_id: int, category_id: int | None) -> None:
    if category_id is None:
        return
    exists = db.scalar(
        select(Category.id).where(Category.id == category_id, Category.workspace_id == workspace_id)
    )
    if exists is None:
        raise InvalidReferenceError("category_id não corresponde a uma categoria sua")


def _apply_filters(
    query: Select[Transaction], workspace_id: int, filters: TransactionFilters
) -> Select[Transaction]:
    query = query.where(Transaction.workspace_id == workspace_id)
    if filters.start_date:
        query = query.where(Transaction.date >= filters.start_date)
    if filters.end_date:
        query = query.where(Transaction.date <= filters.end_date)
    if filters.account_id is not None:
        query = query.where(Transaction.account_id == filters.account_id)
    if filters.category_id is not None:
        query = query.where(Transaction.category_id == filters.category_id)
    if filters.uncategorized is True:
        query = query.where(Transaction.category_id.is_(None))
    elif filters.uncategorized is False:
        query = query.where(Transaction.category_id.is_not(None))
    if filters.kind == "income":
        query = query.where(Transaction.amount > 0)
    elif filters.kind == "expense":
        query = query.where(Transaction.amount < 0)
    if filters.search:
        escaped = filters.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(Transaction.description.ilike(f"%{escaped}%", escape="\\"))
    return query


def list_transactions(
    db: Session, workspace_id: int, filters: TransactionFilters
) -> tuple[list[Transaction], int]:
    filtered = _apply_filters(select(Transaction), workspace_id, filters)
    total = db.scalar(select(func.count()).select_from(filtered.subquery())) or 0
    items = db.scalars(
        filtered.order_by(Transaction.date.desc(), Transaction.id.desc())
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return list(items), total


def create_transaction(
    db: Session, workspace_id: int, author_id: int, data: TransactionCreate
) -> Transaction:
    ensure_account(db, workspace_id, data.account_id)
    _ensure_category(db, workspace_id, data.category_id)
    transaction = Transaction(
        workspace_id=workspace_id, created_by_id=author_id, **data.model_dump()
    )
    if "category_id" in data.model_fields_set:
        # categoria escolhida (ou removida de propósito) pelo usuário: as regras não mexem
        transaction.categorized_by = CategorizedBy.MANUAL
    else:
        apply_rules(transaction, Categorizer.for_workspace(db, workspace_id))
    db.add(transaction)
    db.commit()
    db.refresh(transaction)
    return transaction


def link_entry(db: Session, workspace_id: int, transaction: Transaction, entry_id: int) -> None:
    """Liga a transação ao lançamento que ela pagou e marca o lançamento como pago."""
    entry = db.scalar(
        select(PlannedEntry).where(
            PlannedEntry.id == entry_id, PlannedEntry.workspace_id == workspace_id
        )
    )
    if entry is None:
        raise InvalidReferenceError("planned_entry_id não corresponde a um lançamento seu")
    if transaction.is_transfer:
        raise ConflictError("uma transferência entre as suas contas não paga uma conta do mês")
    if (entry.kind == PlannedKind.EXPENSE) != (transaction.amount < 0):
        raise InvalidReferenceError(
            "uma despesa só pode ser paga por um gasto, e uma entrada só por uma receita"
        )
    taken = db.scalar(
        select(Transaction.id).where(
            Transaction.planned_entry_id == entry_id, Transaction.id != transaction.id
        )
    )
    if taken is not None:
        raise ConflictError("esse lançamento já está ligado a outra transação")
    transaction.planned_entry_id = entry_id
    entry.status = PlannedStatus.PAID
    entry.actual_amount = abs(transaction.amount)


def update_transaction(
    db: Session, workspace_id: int, transaction: Transaction, data: TransactionUpdate
) -> Transaction:
    changes = data.model_dump(exclude_unset=True)
    entry_id = changes.pop("planned_entry_id", ...)
    transfer = changes.get("is_transfer", transaction.is_transfer)
    linked = transaction.planned_entry_id if entry_id is ... else entry_id
    if transfer and linked is not None:
        raise ConflictError(
            "uma transferência entre as suas contas não paga uma conta do mês: solte a "
            "ligação antes"
        )
    if "account_id" in changes:
        ensure_account(db, workspace_id, changes["account_id"])
    if "category_id" in changes:
        _ensure_category(db, workspace_id, changes["category_id"])
    for field, value in changes.items():
        setattr(transaction, field, value)
    if entry_id is None:
        transaction.planned_entry_id = None  # soltar não mexe no lançamento
    elif entry_id is not ...:
        link_entry(db, workspace_id, transaction, entry_id)
    elif "amount" in changes and transaction.planned_entry_id is not None:
        # o valor pago mudou: o lançamento ligado acompanha (e o sinal ainda precisa bater)
        link_entry(db, workspace_id, transaction, transaction.planned_entry_id)
    if "category_id" in changes:
        transaction.categorized_by = CategorizedBy.MANUAL
    elif {"description", "amount"} & changes.keys():
        apply_rules(transaction, Categorizer.for_workspace(db, workspace_id))
    db.commit()
    db.refresh(transaction)
    return transaction


def delete_transaction(db: Session, transaction: Transaction) -> None:
    db.delete(transaction)
    db.commit()


def recategorize(
    db: Session, workspace_id: int, request: RecategorizeRequest
) -> RecategorizeResult:
    """Reaplica as regras atuais. Nunca altera categorizações manuais."""
    query = select(Transaction).where(
        Transaction.workspace_id == workspace_id,
        Transaction.categorized_by.is_distinct_from(CategorizedBy.MANUAL),
    )
    if request.scope == "uncategorized":
        query = query.where(Transaction.category_id.is_(None))
    if request.start_date:
        query = query.where(Transaction.date >= request.start_date)
    if request.end_date:
        query = query.where(Transaction.date <= request.end_date)

    categorizer = Categorizer.for_workspace(db, workspace_id)
    examined = updated = 0
    for transaction in db.scalars(query):
        examined += 1
        updated += apply_rules(transaction, categorizer)
    db.commit()
    return RecategorizeResult(examined=examined, updated=updated)
