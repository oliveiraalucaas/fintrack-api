from fastapi import APIRouter, Response, status

from app.api.deps import CurrentWorkspace, DbSession, EditorWorkspace
from app.schemas.account import AccountCreate, AccountRead, AccountUpdate
from app.services import accounts

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountRead])
def list_accounts(db: DbSession, ws: CurrentWorkspace) -> list[AccountRead]:
    """Lista as contas do usuário com o saldo (soma das transações) de cada uma."""
    return accounts.to_read(db, accounts.list_accounts(db, ws.id))


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(data: AccountCreate, db: DbSession, ws: EditorWorkspace) -> AccountRead:
    return accounts.to_read(db, [accounts.create_account(db, ws.id, data)])[0]


@router.get("/{account_id}", response_model=AccountRead)
def get_account(account_id: int, db: DbSession, ws: CurrentWorkspace) -> AccountRead:
    return accounts.to_read(db, [accounts.get_owned(db, ws.id, account_id)])[0]


@router.patch("/{account_id}", response_model=AccountRead)
def update_account(
    account_id: int, data: AccountUpdate, db: DbSession, ws: EditorWorkspace
) -> AccountRead:
    account = accounts.get_owned(db, ws.id, account_id)
    return accounts.to_read(db, [accounts.update_account(db, account, data)])[0]


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(account_id: int, db: DbSession, ws: EditorWorkspace) -> Response:
    """Apaga a conta. Retorna 409 se ela ainda tiver transações."""
    accounts.delete_account(db, accounts.get_owned(db, ws.id, account_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
