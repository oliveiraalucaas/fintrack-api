import datetime as dt
from decimal import Decimal
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    computed_field,
    model_validator,
)

from app.models.enums import PlannedKind, PlannedStatus
from app.models.planned_entry import MAX_INSTALLMENTS
from app.schemas.budget import Month
from app.schemas.common import Money

PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
Text255 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Person = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class PlannedEntryCreate(BaseModel):
    """Um lançamento; com parcelas, cria uma linha por parcela, uma por mês."""

    kind: PlannedKind
    due_date: dt.date = Field(
        description="Data da parcela atual; as seguintes caem nos meses seguintes"
    )
    description: Text255
    person: Person | None = Field(default=None, description="Obrigatório em `receivable`")
    category_id: int | None = None
    expected_amount: PositiveMoney | None = Field(
        default=None, description="Valor previsto de cada parcela"
    )
    actual_amount: PositiveMoney | None = Field(
        default=None, description="Valor real, só da parcela atual"
    )
    status: PlannedStatus = PlannedStatus.PENDING
    installment_current: int = Field(default=1, ge=1, le=MAX_INSTALLMENTS)
    installment_total: int = Field(default=1, ge=1, le=MAX_INSTALLMENTS)
    expected_date: dt.date | None = Field(
        default=None, description="Data prometida pela pessoa (a receber)"
    )
    notes: str | None = Field(default=None, max_length=2000)
    account_id: int | None = Field(
        default=None,
        description=(
            "Conta de onde o dinheiro saiu (ou em que entrou). Com status `paid`, a parcela "
            "atual ganha uma transação nessa conta, já ligada a ela: aparece no Painel e "
            "conta uma vez só no mês"
        ),
    )

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.account_id is not None and self.status != PlannedStatus.PAID:
            raise ValueError("a conta só vale para o que já foi pago")
        if self.installment_current > self.installment_total:
            raise ValueError("a parcela atual não pode ser maior que o total de parcelas")
        if self.expected_amount is None and self.actual_amount is None:
            raise ValueError("informe o valor previsto ou o valor real")
        if self.kind == PlannedKind.RECEIVABLE and not self.person:
            raise ValueError("valores a receber precisam da pessoa que vai pagar")
        return self


class PlannedEntryUpdate(BaseModel):
    """Campos omitidos não mudam. Como na planilha, marcar como pago pode trazer o valor real.

    `null` não apaga status, data, descrição nem valores, com uma exceção: `status: pending`
    junto com `actual_amount: null` apaga o valor real (desfaz um pagamento lançado por
    engano)."""

    status: PlannedStatus | None = None
    actual_amount: PositiveMoney | None = None
    expected_amount: PositiveMoney | None = None
    due_date: dt.date | None = None
    description: Text255 | None = None
    person: Person | None = None
    category_id: int | None = None
    notes: str | None = Field(default=None, max_length=2000)


class PlannedEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: PlannedKind
    status: PlannedStatus
    due_date: dt.date
    expected_date: dt.date | None
    description: str
    person: str | None
    category_id: int | None
    expected_amount: Money
    actual_amount: Money | None
    series_id: str | None
    installment_number: int
    installment_total: int
    notes: str | None
    created_by_id: int | None = Field(description="Quem lançou (None se a pessoa saiu)")
    created_by_name: str | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def installment_label(self) -> str | None:
        """'3/10' quando é parcelado; vazio quando é à vista."""
        if self.installment_total <= 1:
            return None
        return f"{self.installment_number}/{self.installment_total}"


class PlannedSeriesCreated(BaseModel):
    series_id: str | None
    entries: list[PlannedEntryRead]


class PersonTotal(BaseModel):
    person: str
    total: Money


class MemberSalary(BaseModel):
    user_id: int
    full_name: str
    amount: Money
    pay_day: int


class MonthBalance(BaseModel):
    month: str
    balance: Money


class PlanningSummary(BaseModel):
    """Resumo do mês, com as mesmas contas do Dashboard Financeiro da planilha."""

    month: str
    available_months: list[str]
    salary: Money = Field(
        description="Salário fixo do mês, somando o de cada membro (já entra nas entradas)"
    )
    salary_by_member: list[MemberSalary] = Field(
        description="Salário fixo de cada membro no mês, do maior para o menor"
    )
    extra_income: Money = Field(
        description="Receitas extras lançadas no mês (freelas...), valor real ou o previsto"
    )
    statement_income: Money = Field(
        description="Receitas do extrato no mês que não estão ligadas a um lançamento"
    )
    statement_expenses: Money = Field(
        description="Gastos do extrato no mês (em valor positivo) não ligados a um lançamento"
    )
    statement_count: int = Field(description="Quantas transações avulsas do extrato há no mês")
    total_income: Money = Field(
        description="Entradas do mês: salário fixo + receitas extras + receitas avulsas do extrato"
    )
    receivables_total: Money = Field(description="A receber de terceiros no mês, ainda pendente")
    total_with_receivables: Money = Field(description="Renda total: entradas + a receber")
    expenses_total: Money = Field(
        description=(
            "Despesas do mês: valor real, ou o previsto quando ainda não há real, mais os gastos "
            "avulsos do extrato"
        )
    )
    expenses_expected: Money = Field(
        description="Valores previstos das despesas mais os gastos avulsos do extrato"
    )
    expenses_pending: Money = Field(description="Despesas ainda não pagas")
    current_balance: Money = Field(description="Saldo atual: entradas - despesas")
    forecast_surplus: Money = Field(
        description="Previsão de sobra: renda total - despesas previstas"
    )
    committed_percentage: float = Field(description="Despesas previstas / renda total, em %")
    expenses: list[PlannedEntryRead] = Field(description="Despesas do mês, da maior para a menor")
    receivables: list[PlannedEntryRead]
    receivables_by_person: list[PersonTotal]
    balance_evolution: list[MonthBalance]


class SalaryUpdate(BaseModel):
    """Salva o salário fixo a partir de `effective_from` (padrão: mês atual).

    Vale para esse mês e os seguintes, até o próximo valor salvo; os meses anteriores
    não mudam. Salvar de novo no mesmo mês substitui o valor. `amount` 0 encerra o salário.
    """

    amount: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
    pay_day: int = Field(default=5, ge=1, le=31, description="Dia do pagamento")
    effective_from: Month | None = Field(default=None, description="AAAA-MM")


class SalaryRead(BaseModel):
    amount: Money
    pay_day: int
    effective_from: str = Field(description="AAAA-MM")


class SalaryStatus(BaseModel):
    month: str
    current: SalaryRead | None = Field(description="Salário que vale no mês (None se não há)")
    history: list[SalaryRead]


class SheetRowError(BaseModel):
    sheet: str = Field(description="Aba da planilha")
    line: int = Field(description="Linha na aba, contando o cabeçalho")
    message: str


class SpreadsheetImportResult(BaseModel):
    """O que a planilha traz. Contagens, totais, período e pessoas são dos lançamentos
    novos: as linhas que já estavam no workspace entram só em `duplicates`."""

    dry_run: bool = Field(description="Prévia: nada foi gravado")
    import_id: int | None = Field(
        description="Registro da importação, para desfazer (vazio na prévia ou sem nada novo)"
    )
    rows: int = Field(description="Linhas lidas sem erro")
    new_entries: int = Field(description="Lançamentos novos (gravados, ou a gravar na prévia)")
    duplicates: int = Field(description="Linhas que já estavam no workspace e foram puladas")
    expenses: int
    expenses_total: Money
    incomes: int
    incomes_total: Money
    receivables: int
    receivables_total: Money
    first_due_date: dt.date | None
    last_due_date: dt.date | None
    people: list[str]
    warnings: list[str] = Field(description="Ajustes feitos na importação, para conferir")
    error_count: int
    errors: list[SheetRowError] = Field(description="Linhas com erro (até 50)")


class PlanningImportRead(BaseModel):
    """Uma importação da planilha: quando, quem e o que ela criou (o arquivo não fica)."""

    id: int
    created_at: dt.datetime
    created_by_id: int | None = Field(description="Quem importou (None se a pessoa saiu)")
    created_by_name: str | None
    entry_count: int = Field(description="Lançamentos que a importação criou")
    remaining_entries: int = Field(description="Quantos ainda existem (desfazer apaga estes)")
    first_due_date: dt.date | None
    last_due_date: dt.date | None


class PlanningImportUndone(BaseModel):
    deleted_entries: int


class MatchSuggestion(BaseModel):
    """Transação do extrato que parece ter pago um lançamento do mês."""

    transaction_id: int
    transaction_date: dt.date
    transaction_description: str
    transaction_amount: Money = Field(description="Negativo para gasto, positivo para receita")
    entry_id: int
    entry_kind: PlannedKind
    entry_due_date: dt.date
    entry_description: str
    entry_amount: Money = Field(description="Valor real do lançamento, ou o previsto")
    reason: str = Field(description="Por que o par foi sugerido")
    card_bill: bool = Field(
        default=False,
        description="A transação parece a fatura de um cartão cujas compras já estão no "
        "sistema: ligar faria as compras contarem duas vezes",
    )


class MatchPair(BaseModel):
    transaction_id: int
    entry_id: int


class MatchAccept(BaseModel):
    """Pares a ligar, todos de uma vez (se um falhar, nenhum é ligado)."""

    pairs: list[MatchPair] = Field(min_length=1, max_length=500)


class MatchAccepted(BaseModel):
    linked: int
