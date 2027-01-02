"""Transferências entre as contas da pessoa: achar os pares e marcar.

O caso típico é a fatura do cartão paga pela conta corrente: com os dois extratos
importados, o pagamento aparece como gasto na corrente e como crédito no cartão, e as
compras já estão no cartão. Marcadas como transferência, as duas pontas mudam o saldo de
cada conta, mas saem das receitas, despesas, metas e do resumo do mês.
"""

import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.enums import AccountType
from app.models.planned_entry import PlannedEntry
from app.models.transaction import Transaction
from app.schemas.transaction import (
    BillWarning,
    TransferAccept,
    TransferAccepted,
    TransferSide,
    TransferSuggestion,
)
from app.services.categorization import normalize
from app.services.errors import ConflictError, InvalidReferenceError

MAX_DAYS_APART = 5
# compras do cartão que uma fatura paga: o ciclo de um mês, com folga
BILL_CYCLE_DAYS = 40
BILL_WORDS = ("fatura", "cartao")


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


def _card_ids(db: Session, workspace_id: int) -> set[int]:
    return set(
        db.scalars(
            select(Account.id).where(
                Account.workspace_id == workspace_id, Account.type == AccountType.CREDIT_CARD
            )
        )
    )


def _card_purchases(db: Session, cards: set[int], day: dt.date) -> Decimal:
    """Quanto se gastou nos cartões no ciclo que termina em `day` (o que a fatura paga)."""
    total = db.scalar(
        select(func.sum(Transaction.amount)).where(
            Transaction.account_id.in_(cards),
            Transaction.amount < 0,
            Transaction.is_transfer.is_(False),
            Transaction.date.between(day - dt.timedelta(days=BILL_CYCLE_DAYS), day),
        )
    )
    return -(total or Decimal(0))


def _card_side(db: Session, cards: set[int], payment: Transaction) -> Transaction | None:
    """O crédito do mesmo valor num cartão, em até 5 dias: a outra ponta da fatura."""
    return db.scalar(
        select(Transaction)
        .where(
            Transaction.account_id.in_(cards),
            Transaction.amount == -payment.amount,
            Transaction.is_transfer.is_(False),
            Transaction.planned_entry_id.is_(None),
            Transaction.date.between(
                payment.date - dt.timedelta(days=MAX_DAYS_APART),
                payment.date + dt.timedelta(days=MAX_DAYS_APART),
            ),
        )
        .order_by(func.abs(Transaction.date - payment.date), Transaction.id)
        .limit(1)
    )


def is_card_bill(
    db: Session, workspace_id: int, payment: Transaction, entry: PlannedEntry | None = None
) -> bool:
    """O gasto parece a fatura de um cartão cujas compras já estão no sistema.

    Nesse caso, ligar o pagamento a uma conta do mês faz as compras contarem duas vezes:
    uma no cartão e outra na conta paga. Vale quando o gasto sai de uma conta que não é
    cartão, as compras do ciclo estão em algum cartão e o texto fala em fatura/cartão ou
    o mesmo valor entrou num cartão em até 5 dias."""
    if payment.amount >= 0 or payment.is_transfer:
        return False
    cards = _card_ids(db, workspace_id)
    if not cards or payment.account_id in cards:
        return False
    if _card_purchases(db, cards, payment.date) == 0:
        return False
    text = normalize(f"{payment.description} {entry.description if entry else ''}")
    return any(w in text for w in BILL_WORDS) or _card_side(db, cards, payment) is not None


def bill_warnings(
    db: Session, workspace_id: int, start: dt.date | None = None, end: dt.date | None = None
) -> list[BillWarning]:
    """Faturas de cartão pagas por uma conta do mês: as compras contam duas vezes."""
    query = (
        select(Transaction, PlannedEntry)
        .join(PlannedEntry, PlannedEntry.id == Transaction.planned_entry_id)
        .where(Transaction.workspace_id == workspace_id, Transaction.amount < 0)
    )
    if start:
        query = query.where(Transaction.date >= start)
    if end:
        query = query.where(Transaction.date <= end)
    cards = _card_ids(db, workspace_id)
    warnings = []
    for payment, entry in db.execute(query.order_by(Transaction.date, Transaction.id)):
        if is_card_bill(db, workspace_id, payment, entry):
            warnings.append(
                BillWarning(
                    transaction=TransferSide.model_validate(payment),
                    entry_id=entry.id,
                    entry_description=entry.description,
                    card_purchases=_card_purchases(db, cards, payment.date),
                )
            )
    return warnings


def bill_as_transfer(db: Session, workspace_id: int, payment: Transaction) -> TransferAccepted:
    """Corrige a fatura ligada a uma conta do mês: tira a conta do mês (só a deste mês),
    marca o pagamento como transferência e, se o crédito no cartão já veio, ele também."""
    if payment.planned_entry_id is None:
        raise ConflictError("esse pagamento não está ligado a uma conta do mês")
    entry = db.get(PlannedEntry, payment.planned_entry_id)
    payment.planned_entry_id = None
    payment.is_transfer = True
    marked = 1
    other = _card_side(db, _card_ids(db, workspace_id), payment)
    if other is not None:
        other.is_transfer = True
        marked += 1
    if entry is not None:
        db.delete(entry)
    db.commit()
    return TransferAccepted(marked=marked)
