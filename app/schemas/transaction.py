import datetime as dt
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.enums import CategorizedBy
from app.schemas.common import Money

Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class TransactionCreate(BaseModel):
    account_id: int
    category_id: int | None = None
    date: dt.date
    description: Description
    amount: Money = Field(description="Negativo para despesa, positivo para receita")
    notes: Notes | None = None

    @model_validator(mode="after")
    def _amount_not_zero(self) -> Self:
        if self.amount == 0:
            raise ValueError("amount não pode ser zero")
        return self


class TransactionUpdate(BaseModel):
    """Atualização parcial: só os campos enviados mudam. `category_id: null` remove a categoria."""

    account_id: int | None = None
    category_id: int | None = None
    date: dt.date | None = None
    description: Description | None = None
    amount: Money | None = None
    notes: Notes | None = None
    planned_entry_id: int | None = Field(
        None,
        description=(
            "Lançamento do mês que esta transação pagou (despesa com valor negativo; entrada "
            "ou a receber com valor positivo). Ligar marca o lançamento como pago com o valor "
            "da transação; `null` solta, e o lançamento continua como está."
        ),
    )
    is_transfer: bool | None = Field(
        None,
        description=(
            "true: dinheiro entre as suas contas (fatura do cartão paga pela conta corrente, "
            "guardar na poupança). Fica fora das receitas, despesas, metas e do mês"
        ),
    )

    @model_validator(mode="after")
    def _validate(self) -> Self:
        for field in ("account_id", "date", "description", "amount", "is_transfer"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} não pode ser nulo")
        if self.amount is not None and self.amount == 0:
            raise ValueError("amount não pode ser zero")
        return self


class TransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    category_id: int | None
    date: dt.date
    description: str
    amount: Money
    notes: str | None
    import_id: int | None
    planned_entry_id: int | None = Field(
        description="Lançamento do mês que ela pagou; ligada, não soma de novo no resumo do mês"
    )
    is_transfer: bool = Field(
        description="Entre as suas contas: conta no saldo da conta, não como receita ou despesa"
    )
    categorized_by: CategorizedBy | None = Field(
        description="manual: escolhida pelo usuário; rule: aplicada por uma regra"
    )
    created_by_id: int | None = Field(description="Quem lançou (None se a pessoa saiu)")
    created_by_name: str | None
    created_at: datetime


class TransactionFilters(BaseModel):
    """Filtros da listagem de transações (todos opcionais, combinados com E)."""

    model_config = ConfigDict(extra="forbid")

    start_date: dt.date | None = Field(None, description="Data inicial (inclusiva)")
    end_date: dt.date | None = Field(None, description="Data final (inclusiva)")
    account_id: int | None = None
    category_id: int | None = None
    uncategorized: bool | None = Field(None, description="true: só as sem categoria")
    kind: Literal["income", "expense"] | None = Field(
        None, description="income: valores positivos; expense: negativos"
    )
    search: str | None = Field(None, max_length=100, description="Busca na descrição")
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0)

    @model_validator(mode="after")
    def _valid_period(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date precisa ser anterior ou igual a end_date")
        return self


class RecategorizeRequest(BaseModel):
    scope: Literal["uncategorized", "automatic"] = Field(
        "uncategorized",
        description=(
            "uncategorized: só as transações sem categoria; automatic: também as que já foram "
            "categorizadas por regra. Categorizações manuais nunca são alteradas."
        ),
    )
    start_date: dt.date | None = None
    end_date: dt.date | None = None


class RecategorizeResult(BaseModel):
    examined: int
    updated: int


class TransferSide(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    date: dt.date
    description: str
    amount: Money


class TransferSuggestion(BaseModel):
    """Uma saída de uma conta e uma entrada do mesmo valor em outra, em datas próximas."""

    outgoing: TransferSide
    incoming: TransferSide
    days_apart: int


class BillWarning(BaseModel):
    """Fatura de cartão paga por uma conta do mês: as compras do cartão contam duas vezes."""

    transaction: TransferSide
    entry_id: int
    entry_description: str
    card_purchases: Money = Field(description="Compras nos cartões no ciclo da fatura")


class TransferPair(BaseModel):
    outgoing_id: int
    incoming_id: int


class TransferAccept(BaseModel):
    pairs: list[TransferPair] = Field(min_length=1, max_length=500)


class TransferAccepted(BaseModel):
    marked: int = Field(description="Quantas transações passaram a ser transferência")
