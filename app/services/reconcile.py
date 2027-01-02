"""Ligar o extrato aos lançamentos do mês: qual transação pagou qual conta.

O resumo do mês soma o extrato avulso. Quando a conta "Aluguel" está no planejamento e o
boleto do aluguel veio no extrato, os dois contariam. As sugestões daqui apontam esses
pares; ligar a transação marca o lançamento como pago com o valor dela e ela deixa de
somar sozinha.
"""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import PlannedKind
from app.models.planned_entry import PlannedEntry
from app.models.transaction import Transaction
from app.schemas.planning import MatchSuggestion
from app.services import planning, transactions, transfers
from app.services.budgets import month_bounds
from app.services.categorization import normalize
from app.services.errors import DomainError

SAME_AMOUNT = Decimal("0.01")  # até 1% de diferença: "mesmo valor"
SIMILAR_AMOUNT = Decimal("0.30")  # com descrição parecida, aceita até 30% (conta de luz...)
SAME_AMOUNT_DAYS = 10  # só pelo valor, a data precisa estar perto do vencimento
# palavras de extrato que não dizem o que foi pago
NOISE = {
    "automatico",
    "boleto",
    "compra",
    "debito",
    "enviado",
    "pagamento",
    "recebido",
    "transferencia",
}


def _words(text: str) -> set[str]:
    cleaned = "".join(c if c.isalnum() else " " for c in normalize(text))
    return {w for w in cleaned.split() if len(w) >= 4 and w not in NOISE}


def _gap(entry: PlannedEntry, transaction: Transaction) -> Decimal:
    """Diferença relativa entre o valor da transação e o do lançamento."""
    expected = planning.effective_amount(entry)
    return abs(abs(transaction.amount) - expected) / expected


def _candidates(
    db: Session, workspace_id: int, month: str
) -> tuple[list[PlannedEntry], list[Transaction]]:
    start, end = month_bounds(month)
    linked = select(Transaction.planned_entry_id).where(
        Transaction.workspace_id == workspace_id, Transaction.planned_entry_id.is_not(None)
    )
    entries = db.scalars(
        select(PlannedEntry).where(
            PlannedEntry.workspace_id == workspace_id,
            PlannedEntry.due_date.between(start, end),
            PlannedEntry.id.not_in(linked),
        )
    )
    loose = db.scalars(
        select(Transaction).where(
            Transaction.workspace_id == workspace_id,
            Transaction.planned_entry_id.is_(None),
            Transaction.is_transfer.is_(False),
            Transaction.date.between(start, end),
        )
    )
    return list(entries), list(loose)


def suggest(db: Session, workspace_id: int, month: str) -> list[MatchSuggestion]:
    """Pares (transação, lançamento) do mês que parecem ser a mesma coisa.

    Vale um par quando o sinal bate (gasto com despesa, receita com entrada ou a receber) e
    a descrição tem palavra em comum com valor parecido, ou o valor é o mesmo com data
    perto do vencimento. Cada transação e cada lançamento entram em um par só, do mais
    provável para o menos."""
    entries, loose = _candidates(db, workspace_id, month)
    scored: list[tuple[tuple[int, Decimal, int], PlannedEntry, Transaction, str]] = []
    for entry in entries:
        entry_words = _words(f"{entry.description} {entry.person or ''}")
        for transaction in loose:
            if (entry.kind == PlannedKind.EXPENSE) != (transaction.amount < 0):
                continue
            gap = _gap(entry, transaction)
            days = abs((transaction.date - entry.due_date).days)
            similar = bool(entry_words & _words(transaction.description))
            if similar and gap <= SIMILAR_AMOUNT:
                reason = "descrição parecida"
            elif gap <= SAME_AMOUNT and days <= SAME_AMOUNT_DAYS:
                reason = "mesmo valor e data próxima"
            else:
                continue
            scored.append(((0 if similar else 1, gap, days), entry, transaction, reason))

    taken_entries: set[int] = set()
    taken_transactions: set[int] = set()
    suggestions: list[MatchSuggestion] = []
    for _, entry, transaction, reason in sorted(
        scored, key=lambda item: (item[0], item[1].id, item[2].id)
    ):
        if entry.id in taken_entries or transaction.id in taken_transactions:
            continue
        taken_entries.add(entry.id)
        taken_transactions.add(transaction.id)
        suggestions.append(
            MatchSuggestion(
                transaction_id=transaction.id,
                transaction_date=transaction.date,
                transaction_description=transaction.description,
                transaction_amount=transaction.amount,
                entry_id=entry.id,
                entry_kind=entry.kind,
                entry_due_date=entry.due_date,
                entry_description=entry.description,
                entry_amount=planning.effective_amount(entry),
                reason=reason,
                card_bill=transfers.is_card_bill(db, workspace_id, transaction, entry),
            )
        )
    suggestions.sort(key=lambda s: (s.transaction_date, s.transaction_id))
    return suggestions


def accept(db: Session, workspace_id: int, pairs: list[tuple[int, int]]) -> int:
    """Liga cada transação ao seu lançamento (tudo ou nada). Devolve quantos ligou."""
    try:
        for transaction_id, entry_id in pairs:
            transaction = transactions.get_owned(db, workspace_id, transaction_id)
            transactions.link_entry(db, workspace_id, transaction, entry_id)
            db.flush()  # o próximo par já enxerga esta ligação
    except DomainError:
        db.rollback()
        raise
    db.commit()
    return len(pairs)


def accept_all(db: Session, workspace_id: int, month: str) -> int:
    """Aceita todas as sugestões do mês (usado pela conta demo)."""
    found = suggest(db, workspace_id, month)
    return accept(db, workspace_id, [(s.transaction_id, s.entry_id) for s in found])
