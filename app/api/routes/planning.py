from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession, Today
from app.models.enums import PlannedKind, PlannedStatus
from app.schemas.budget import Month
from app.schemas.planning import (
    PlannedEntryCreate,
    PlannedEntryRead,
    PlannedEntryUpdate,
    PlannedSeriesCreated,
    PlanningSummary,
    SalaryStatus,
    SalaryUpdate,
)
from app.services import planning

router = APIRouter(prefix="/planning", tags=["planning"])


@router.get("/summary", response_model=PlanningSummary)
def planning_summary(
    db: DbSession,
    user: CurrentUser,
    today: Today,
    month: Annotated[Month | None, Query(description="AAAA-MM; padrão: mês atual")] = None,
) -> PlanningSummary:
    """Resumo do mês: entradas, renda total, despesas, saldo atual, previsão de sobra,
    a receber de terceiros (por pessoa) e a evolução do saldo mês a mês."""
    return planning.summary(db, user.id, month or today.strftime("%Y-%m"))


@router.get("/salary", response_model=SalaryStatus)
def get_salary(
    db: DbSession,
    user: CurrentUser,
    today: Today,
    month: Annotated[Month | None, Query(description="AAAA-MM; padrão: mês atual")] = None,
) -> SalaryStatus:
    """Salário fixo que vale no mês e o histórico de valores."""
    return planning.salary_status(db, user.id, month or today.strftime("%Y-%m"))


@router.put("/salary", response_model=SalaryStatus)
def set_salary(data: SalaryUpdate, db: DbSession, user: CurrentUser, today: Today) -> SalaryStatus:
    """Salva o salário fixo a partir de um mês: vale para ele e os seguintes, até o próximo
    valor salvo. Os meses anteriores não mudam. `amount` 0 encerra o salário."""
    return planning.set_salary(db, user.id, data, today.strftime("%Y-%m"))


@router.get("/entries", response_model=list[PlannedEntryRead])
def list_entries(
    db: DbSession,
    user: CurrentUser,
    month: Annotated[Month | None, Query(description="AAAA-MM")] = None,
    kind: PlannedKind | None = None,
    status_: Annotated[PlannedStatus | None, Query(alias="status")] = None,
    person: Annotated[str | None, Query(max_length=80)] = None,
) -> list[PlannedEntryRead]:
    entries = planning.list_entries(
        db, user.id, month=month, kind=kind, status=status_, person=person
    )
    return [PlannedEntryRead.model_validate(e) for e in entries]


@router.post("/entries", response_model=PlannedSeriesCreated, status_code=status.HTTP_201_CREATED)
def create_entries(
    data: PlannedEntryCreate, db: DbSession, user: CurrentUser
) -> PlannedSeriesCreated:
    """Cria um lançamento. Com `installment_total` > 1, cria da parcela atual até a última,
    uma por mês: só a atual recebe o valor real e o status informados."""
    entries = planning.create_series(db, user.id, data)
    return PlannedSeriesCreated(
        series_id=entries[0].series_id,
        entries=[PlannedEntryRead.model_validate(e) for e in entries],
    )


@router.get("/people", response_model=list[str])
def list_people(db: DbSession, user: CurrentUser) -> list[str]:
    """Pessoas já usadas nos lançamentos, para sugerir no formulário."""
    return planning.list_people(db, user.id)


@router.get("/entries/{entry_id}", response_model=PlannedEntryRead)
def get_entry(entry_id: int, db: DbSession, user: CurrentUser) -> PlannedEntryRead:
    return PlannedEntryRead.model_validate(planning.get_owned(db, user.id, entry_id))


@router.patch("/entries/{entry_id}", response_model=PlannedEntryRead)
def update_entry(
    entry_id: int, data: PlannedEntryUpdate, db: DbSession, user: CurrentUser
) -> PlannedEntryRead:
    """Muda status, valor real ou outros campos de uma parcela (ex.: marcar como paga)."""
    entry = planning.get_owned(db, user.id, entry_id)
    return PlannedEntryRead.model_validate(planning.update_entry(db, entry, data))


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    entry_id: int,
    db: DbSession,
    user: CurrentUser,
    whole_series: Annotated[
        bool, Query(description="Apaga também as outras parcelas da mesma compra")
    ] = False,
) -> Response:
    entry = planning.get_owned(db, user.id, entry_id)
    planning.delete_entry(db, entry, whole_series=whole_series)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
