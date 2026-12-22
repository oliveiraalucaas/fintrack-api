from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.account import AccountCreate, AccountRead, AccountUpdate
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError


def get_owned(db: Session, workspace_id: int, account_id: int) -> Account:
    account = db.scalar(
        select(Account).where(Account.id == account_id, Account.workspace_id == workspace_id)
    )
    if account is None:
        raise NotFoundError("conta não encontrada")
    return account


def get_owned_or_invalid(db: Session, workspace_id: int, account_id: int) -> Account:
    """Como get_owned, mas para um id que veio no corpo da requisição (422, não 404)."""
    try:
        return get_owned(db, workspace_id, account_id)
    except NotFoundError as exc:
        raise InvalidReferenceError("account_id não corresponde a uma conta sua") from exc


def _balances(db: Session, account_ids: list[int]) -> dict[int, Decimal]:
    if not account_ids:
        return {}
    rows = db.execute(
        select(Transaction.account_id, func.sum(Transaction.amount))
        .where(Transaction.account_id.in_(account_ids))
        .group_by(Transaction.account_id)
    ).all()
    return {account_id: total for account_id, total in rows}


def to_read(db: Session, accounts: list[Account]) -> list[AccountRead]:
    balances = _balances(db, [a.id for a in accounts])
    return [
        AccountRead(
            id=a.id,
            name=a.name,
            type=a.type,
            balance=balances.get(a.id, Decimal("0.00")),
            created_at=a.created_at,
        )
        for a in accounts
    ]


def list_accounts(db: Session, workspace_id: int) -> list[Account]:
    return list(
        db.scalars(
            select(Account).where(Account.workspace_id == workspace_id).order_by(Account.name)
        )
    )


def _commit_unique(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("já existe uma conta com esse nome") from exc


def create_account(db: Session, workspace_id: int, data: AccountCreate) -> Account:
    account = Account(workspace_id=workspace_id, name=data.name, type=data.type)
    db.add(account)
    _commit_unique(db)
    db.refresh(account)
    return account


def update_account(db: Session, account: Account, data: AccountUpdate) -> Account:
    for field, value in data.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(account, field, value)
    _commit_unique(db)
    db.refresh(account)
    return account


def delete_account(db: Session, account: Account) -> None:
    has_transactions = db.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == account.id)
    )
    if has_transactions:
        raise ConflictError("a conta tem transações; apague ou mova as transações antes")
    db.delete(account)
    db.commit()
