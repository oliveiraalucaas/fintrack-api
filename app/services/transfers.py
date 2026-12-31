"""Transferências entre as contas da pessoa: achar os pares e marcar.

O caso típico é a fatura do cartão paga pela conta corrente: com os dois extratos
importados, o pagamento aparece como gasto na corrente e como crédito no cartão, e as
compras já estão no cartão. Marcadas como transferência, as duas pontas mudam o saldo de
cada conta, mas saem das receitas, despesas, metas e do resumo do mês.
"""

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.transaction import Transaction
from app.schemas.transaction import (
    TransferAccept,
    TransferAccepted,
    TransferSide,
    TransferSuggestion,
)
from app.services.errors import ConflictError, InvalidReferenceError

MAX_DAYS_APART = 5


def _free(
    db: Session, workspace_id: int, start: dt.date | None, end: dt.date | None
) -> list[Transaction]:
    """As transações que podem virar uma ponta: nem transferência nem ligadas a uma conta."""
    query = select(Transaction).where(
        Transaction.workspace_id == workspace_id,
        Transaction.is_transfer.is_(False),
        Transaction.planned_entry_id.is_(None),
    )
    # a outra ponta pode cair alguns dias fora do período
    if start:
        query = query.where(Transaction.date >= start - dt.timedelta(days=MAX_DAYS_APART))
    if end:
        query = query.where(Transaction.date <= end + dt.timedelta(days=MAX_DAYS_APART))
    return list(db.scalars(query.order_by(Transaction.date, Transaction.id)))


def suggest(
    db: Session, workspace_id: int, start: dt.date | None = None, end: dt.date | None = None
) -> list[TransferSuggestion]:
    """Uma saída e uma entrada do mesmo valor, em contas diferentes, com até 5 dias entre
    elas. Cada transação entra em um par só, primeiro os de datas mais próximas."""
    free = _free(db, workspace_id, start, end)
    outgoing = [t for t in free if t.amount < 0]
    incoming = [t for t in free if t.amount > 0]
    scored = [
        (abs((inc.date - out.date).days), out.date, out.id, inc.id, out, inc)
        for out in outgoing
        for inc in incoming
        if inc.account_id != out.account_id
        and inc.amount == -out.amount
        and abs((inc.date - out.date).days) <= MAX_DAYS_APART
    ]
    used: set[int] = set()
    pairs = []
    for days, *_, out, inc in sorted(scored, key=lambda s: s[:4]):
        if out.id in used or inc.id in used:
            continue
        in_period = any(
            (start is None or t.date >= start) and (end is None or t.date <= end)
            for t in (out, inc)
        )
        if not in_period:
            continue
        used |= {out.id, inc.id}
        pairs.append(
            TransferSuggestion(
                outgoing=TransferSide.model_validate(out),
                incoming=TransferSide.model_validate(inc),
                days_apart=days,
            )
        )
    return sorted(pairs, key=lambda p: (p.outgoing.date, p.outgoing.id))


def accept(db: Session, workspace_id: int, data: TransferAccept) -> TransferAccepted:
    """Marca as duas pontas de cada par. Tudo ou nada: um par inválido não marca nenhum."""
    ids = [i for pair in data.pairs for i in (pair.outgoing_id, pair.incoming_id)]
    if len(set(ids)) != len(ids):
        raise InvalidReferenceError("cada transação só pode estar em um par")
    found = {
        t.id: t
        for t in db.scalars(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id, Transaction.id.in_(ids)
            )
        )
    }
    if len(found) != len(ids):
        raise InvalidReferenceError("transação não encontrada neste workspace")
    for pair in data.pairs:
        out, inc = found[pair.outgoing_id], found[pair.incoming_id]
        if out.amount >= 0 or inc.amount <= 0 or inc.amount != -out.amount:
            raise InvalidReferenceError(
                "um par precisa de uma saída e de uma entrada com o mesmo valor"
            )
        if out.account_id == inc.account_id:
            raise InvalidReferenceError("as duas pontas precisam ser de contas diferentes")
        if out.planned_entry_id is not None or inc.planned_entry_id is not None:
            raise ConflictError("uma das transações paga uma conta do mês: solte a ligação antes")
    for transaction in found.values():
        transaction.is_transfer = True
    db.commit()
    return TransferAccepted(marked=len(found))
