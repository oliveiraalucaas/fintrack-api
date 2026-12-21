from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.enums import AccountType
from app.schemas.common import Money

AccountName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class AccountCreate(BaseModel):
    name: AccountName
    type: AccountType = AccountType.CHECKING


class AccountUpdate(BaseModel):
    name: AccountName | None = None
    type: AccountType | None = None


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    type: AccountType
    balance: Money = Field(description="Soma de todas as transações da conta")
    created_at: datetime
