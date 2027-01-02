import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentWorkspace, DbSession, EditorWorkspace
from app.schemas.common import Page
from app.schemas.transaction import (
    BillWarning,
    RecategorizeRequest,
    RecategorizeResult,
    TransactionCreate,
    TransactionFilters,
    TransactionRead,
    TransactionUpdate,
    TransferAccept,
    TransferAccepted,
    TransferSuggestion,
)
from app.services import transactions, transfers

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=Page[TransactionRead])
def list_transactions(
    filters: Annotated[TransactionFilters, Query()], db: DbSession, ws: CurrentWorkspace
) -> Page[TransactionRead]:
    """Lista paginada, da mais recente para a mais antiga, com filtros opcionais."""
    items, total = transactions.list_transactions(db, ws.id, filters)
    return Page(
        items=[TransactionRead.model_validate(t) for t in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.post("", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
def create_transaction(
    data: TransactionCreate, db: DbSession, ws: EditorWorkspace
) -> TransactionRead:
    return TransactionRead.model_validate(
        transactions.create_transaction(db, ws.id, ws.user.id, data)
    )


@router.post("/recategorize", response_model=RecategorizeResult)
def recategorize(
    db: DbSession, ws: EditorWorkspace, request: RecategorizeRequest | None = None
) -> RecategorizeResult:
    """Reaplica as regras de categorização (por exemplo, depois de criar ou editar regras).

    Transações categorizadas à mão nunca são alteradas.
    """
    return transactions.recategorize(db, ws.id, request or RecategorizeRequest())


@router.get("/transfers/suggestions", response_model=list[TransferSuggestion])
def transfer_suggestions(
    db: DbSession,
    ws: CurrentWorkspace,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
) -> list[TransferSuggestion]:
    """Pares que parecem dinheiro entre as suas contas: uma saída e uma entrada do mesmo
    valor, em contas diferentes, com até 5 dias entre elas (ex.: a fatura do cartão paga
    pela conta corrente, com os dois extratos importados). Basta uma das pontas no período."""
    return transfers.suggest(db, ws.id, start_date, end_date)


@router.post("/transfers", response_model=TransferAccepted)
def mark_transfers(data: TransferAccept, db: DbSession, ws: EditorWorkspace) -> TransferAccepted:
    """Marca os pares como transferência: as duas pontas continuam no saldo de cada conta,
    mas saem das receitas, despesas, metas e do resumo do mês. Tudo ou nada."""
    return transfers.accept(db, ws.id, data)


@router.get("/transfers/bill-warnings", response_model=list[BillWarning])
def bill_warnings(
    db: DbSession,
    ws: CurrentWorkspace,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
) -> list[BillWarning]:
    """Faturas de cartão ligadas a uma conta do mês com as compras do cartão já no sistema:
    as compras contam duas vezes (no cartão e na conta paga)."""
    return transfers.bill_warnings(db, ws.id, start_date, end_date)


@router.post("/{transaction_id}/bill-as-transfer", response_model=TransferAccepted)
def bill_as_transfer(transaction_id: int, db: DbSession, ws: EditorWorkspace) -> TransferAccepted:
    """Corrige uma fatura ligada: exclui a conta do mês que ela pagava, marca o pagamento
    como transferência e também o crédito no cartão, se ele já veio no extrato."""
    payment = transactions.get_owned(db, ws.id, transaction_id)
    return transfers.bill_as_transfer(db, ws.id, payment)


@router.get("/{transaction_id}", response_model=TransactionRead)
def get_transaction(transaction_id: int, db: DbSession, ws: CurrentWorkspace) -> TransactionRead:
    return TransactionRead.model_validate(transactions.get_owned(db, ws.id, transaction_id))


@router.patch("/{transaction_id}", response_model=TransactionRead)
def update_transaction(
    transaction_id: int, data: TransactionUpdate, db: DbSession, ws: EditorWorkspace
) -> TransactionRead:
    transaction = transactions.get_owned(db, ws.id, transaction_id)
    updated = transactions.update_transaction(db, ws.id, transaction, data)
    return TransactionRead.model_validate(updated)


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(transaction_id: int, db: DbSession, ws: EditorWorkspace) -> Response:
    transactions.delete_transaction(db, transactions.get_owned(db, ws.id, transaction_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
