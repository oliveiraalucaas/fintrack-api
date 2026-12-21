from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.common import Page
from app.schemas.transaction import (
    RecategorizeRequest,
    RecategorizeResult,
    TransactionCreate,
    TransactionFilters,
    TransactionRead,
    TransactionUpdate,
)
from app.services import transactions

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=Page[TransactionRead])
def list_transactions(
    filters: Annotated[TransactionFilters, Query()], db: DbSession, user: CurrentUser
) -> Page[TransactionRead]:
    """Lista paginada, da mais recente para a mais antiga, com filtros opcionais."""
    items, total = transactions.list_transactions(db, user.id, filters)
    return Page(
        items=[TransactionRead.model_validate(t) for t in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.post("", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
def create_transaction(
    data: TransactionCreate, db: DbSession, user: CurrentUser
) -> TransactionRead:
    return TransactionRead.model_validate(transactions.create_transaction(db, user.id, data))


@router.post("/recategorize", response_model=RecategorizeResult)
def recategorize(
    db: DbSession, user: CurrentUser, request: RecategorizeRequest | None = None
) -> RecategorizeResult:
    """Reaplica as regras de categorização (por exemplo, depois de criar ou editar regras).

    Transações categorizadas à mão nunca são alteradas.
    """
    return transactions.recategorize(db, user.id, request or RecategorizeRequest())


@router.get("/{transaction_id}", response_model=TransactionRead)
def get_transaction(transaction_id: int, db: DbSession, user: CurrentUser) -> TransactionRead:
    return TransactionRead.model_validate(transactions.get_owned(db, user.id, transaction_id))


@router.patch("/{transaction_id}", response_model=TransactionRead)
def update_transaction(
    transaction_id: int, data: TransactionUpdate, db: DbSession, user: CurrentUser
) -> TransactionRead:
    transaction = transactions.get_owned(db, user.id, transaction_id)
    updated = transactions.update_transaction(db, user.id, transaction, data)
    return TransactionRead.model_validate(updated)


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(transaction_id: int, db: DbSession, user: CurrentUser) -> Response:
    transactions.delete_transaction(db, transactions.get_owned(db, user.id, transaction_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
