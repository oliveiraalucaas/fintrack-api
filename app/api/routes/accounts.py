from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.account import AccountCreate, AccountRead, AccountUpdate
from app.services import accounts

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountRead])
def list_accounts(db: DbSession, user: CurrentUser) -> list[AccountRead]:
    """Lista as contas do usuário com o saldo (soma das transações) de cada uma."""
    return accounts.to_read(db, accounts.list_accounts(db, user.id))


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(data: AccountCreate, db: DbSession, user: CurrentUser) -> AccountRead:
    return accounts.to_read(db, [accounts.create_account(db, user.id, data)])[0]


@router.get("/{account_id}", response_model=AccountRead)
def get_account(account_id: int, db: DbSession, user: CurrentUser) -> AccountRead:
    return accounts.to_read(db, [accounts.get_owned(db, user.id, account_id)])[0]


@router.patch("/{account_id}", response_model=AccountRead)
def update_account(
    account_id: int, data: AccountUpdate, db: DbSession, user: CurrentUser
) -> AccountRead:
    account = accounts.get_owned(db, user.id, account_id)
    return accounts.to_read(db, [accounts.update_account(db, account, data)])[0]


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(account_id: int, db: DbSession, user: CurrentUser) -> Response:
    """Apaga a conta. Retorna 409 se ela ainda tiver transações."""
    accounts.delete_account(db, accounts.get_owned(db, user.id, account_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
