from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, File, Query, Response, UploadFile, status

from app.api.deps import CurrentWorkspace, DbSession, EditorWorkspace, Today, ensure_not_demo
from app.core.config import get_settings
from app.models.enums import PlannedKind, PlannedStatus
from app.schemas.budget import Month
from app.schemas.planning import (
    MatchAccept,
    MatchAccepted,
    MatchSuggestion,
    PlannedEntryCreate,
    PlannedEntryRead,
    PlannedEntryUpdate,
    PlannedSeriesCreated,
    PlanningImportRead,
    PlanningImportUndone,
    PlanningSummary,
    SalaryStatus,
    SalaryUpdate,
    SpreadsheetImportResult,
)
from app.services import imports, planning, planning_import, planning_template, reconcile
from app.services import rate_limit as rate_limits

router = APIRouter(prefix="/planning", tags=["planning"])
XLSX_TEMPLATE_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@lru_cache(maxsize=1)
def _template() -> bytes:
    return planning_template.build()


DEMO_IMPORT = "a conta demo é pública: crie uma conta para importar a sua planilha"


@router.get("/summary", response_model=PlanningSummary)
def planning_summary(
    db: DbSession,
    ws: CurrentWorkspace,
    today: Today,
    month: Annotated[Month | None, Query(description="AAAA-MM; padrão: mês atual")] = None,
) -> PlanningSummary:
    """Resumo do mês: entradas, renda total, despesas, saldo atual, previsão de sobra,
    a receber de terceiros (por pessoa) e a evolução do saldo mês a mês."""
    return planning.summary(db, ws.id, month or today.strftime("%Y-%m"))


@router.get("/matches", response_model=list[MatchSuggestion])
def planning_matches(
    db: DbSession,
    ws: CurrentWorkspace,
    today: Today,
    month: Annotated[Month | None, Query(description="AAAA-MM; padrão: mês atual")] = None,
) -> list[MatchSuggestion]:
    """Transações do extrato que parecem ter pago lançamentos do mês. Ligar o par evita
    contar a mesma conta duas vezes no resumo."""
    return reconcile.suggest(db, ws.id, month or today.strftime("%Y-%m"))


@router.post("/matches", response_model=MatchAccepted)
def accept_matches(db: DbSession, ws: EditorWorkspace, body: MatchAccept) -> MatchAccepted:
    """Liga as transações aos lançamentos (cada lançamento fica pago com o valor da sua)."""
    pairs = [(p.transaction_id, p.entry_id) for p in body.pairs]
    return MatchAccepted(linked=reconcile.accept(db, ws.id, pairs))


@router.get("/salary", response_model=SalaryStatus)
def get_salary(
    db: DbSession,
    ws: CurrentWorkspace,
    today: Today,
    month: Annotated[Month | None, Query(description="AAAA-MM; padrão: mês atual")] = None,
) -> SalaryStatus:
    """O seu salário fixo neste workspace: o que vale no mês e o histórico de valores."""
    return planning.salary_status(db, ws.id, ws.user.id, month or today.strftime("%Y-%m"))


@router.put("/salary", response_model=SalaryStatus)
def set_salary(
    data: SalaryUpdate, db: DbSession, ws: EditorWorkspace, today: Today
) -> SalaryStatus:
    """Salva o seu salário fixo neste workspace a partir de um mês: vale para ele e os
    seguintes, até o próximo valor salvo. Os meses anteriores não mudam. `amount` 0
    encerra o salário. Num workspace com mais membros, a renda do mês soma o de todos."""
    return planning.set_salary(db, ws.id, ws.user.id, data, today.strftime("%Y-%m"))


@router.get("/entries", response_model=list[PlannedEntryRead])
def list_entries(
    db: DbSession,
    ws: CurrentWorkspace,
    month: Annotated[Month | None, Query(description="AAAA-MM")] = None,
    kind: PlannedKind | None = None,
    status_: Annotated[PlannedStatus | None, Query(alias="status")] = None,
    person: Annotated[str | None, Query(max_length=80)] = None,
    created_by: Annotated[
        int | None, Query(description="Só os lançamentos feitos por este membro (user_id)")
    ] = None,
) -> list[PlannedEntryRead]:
    entries = planning.list_entries(
        db, ws.id, month=month, kind=kind, status=status_, person=person, created_by=created_by
    )
    return [PlannedEntryRead.model_validate(e) for e in entries]


@router.post("/entries", response_model=PlannedSeriesCreated, status_code=status.HTTP_201_CREATED)
def create_entries(
    data: PlannedEntryCreate, db: DbSession, ws: EditorWorkspace
) -> PlannedSeriesCreated:
    """Cria um lançamento. Com `installment_total` > 1, cria da parcela atual até a última,
    uma por mês: só a atual recebe o valor real e o status informados."""
    entries = planning.create_series(db, ws.id, ws.user.id, data)
    return PlannedSeriesCreated(
        series_id=entries[0].series_id,
        entries=[PlannedEntryRead.model_validate(e) for e in entries],
    )


@router.get("/people", response_model=list[str])
def list_people(db: DbSession, ws: CurrentWorkspace) -> list[str]:
    """Pessoas já usadas nos lançamentos, para sugerir no formulário."""
    return planning.list_people(db, ws.id)


@router.get("/entries/{entry_id}", response_model=PlannedEntryRead)
def get_entry(entry_id: int, db: DbSession, ws: CurrentWorkspace) -> PlannedEntryRead:
    return PlannedEntryRead.model_validate(planning.get_owned(db, ws.id, entry_id))


@router.patch("/entries/{entry_id}", response_model=PlannedEntryRead)
def update_entry(
    entry_id: int, data: PlannedEntryUpdate, db: DbSession, ws: EditorWorkspace
) -> PlannedEntryRead:
    """Muda status, valor real ou outros campos de uma parcela (ex.: marcar como paga)."""
    entry = planning.get_owned(db, ws.id, entry_id)
    return PlannedEntryRead.model_validate(planning.update_entry(db, entry, data))


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    entry_id: int,
    db: DbSession,
    ws: EditorWorkspace,
    whole_series: Annotated[
        bool, Query(description="Apaga também as outras parcelas da mesma compra")
    ] = False,
) -> Response:
    entry = planning.get_owned(db, ws.id, entry_id)
    planning.delete_entry(db, entry, whole_series=whole_series)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/import/template",
    response_class=Response,
    responses={200: {"content": {XLSX_TEMPLATE_TYPE: {}}, "description": "O modelo em .xlsx"}},
)
def import_template() -> Response:
    """Baixa o modelo de planilha para importar (abas Lançamentos e A_Receber, com o
    cabeçalho certo, listas de opções e uma aba "Como preencher" com exemplos).
    Não precisa de login: o modelo não tem dados de ninguém."""
    return Response(
        content=_template(),
        media_type=XLSX_TEMPLATE_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{planning_template.FILENAME}"',
            "Cache-Control": "public, max-age=3600",
        },
    )


@router.post("/import", response_model=SpreadsheetImportResult)
def import_spreadsheet(
    db: DbSession,
    ws: EditorWorkspace,
    response: Response,
    file: Annotated[UploadFile, File(description="Planilha .xlsx (até 2 MB)")],
    dry_run: Annotated[
        bool, Query(description="Prévia: confere a planilha sem gravar nada")
    ] = False,
) -> SpreadsheetImportResult:
    """Importa a planilha do Dashboard Financeiro (do Google Sheets, baixada em .xlsx).

    - Aba **Lançamentos**: Data, Tipo (Despesa ou Entrada), Descrição e Valor Previsto;
      opcionais: Categoria, Pessoa, Parcela (3/10), Valor Real, Status (Pendente ou Pago)
      e Observações.
    - Aba **A_Receber**: Data, Pessoa, Descrição e Valor Parcela; opcionais: Parcela
      Atual, Parcela Total, Status (Pendente ou Recebido) e Data Prevista.

    Cada linha vira um lançamento: a planilha já tem uma linha por parcela, e as parcelas
    da mesma compra ficam numa série. Se alguma linha tiver erro, nada é gravado (confira
    antes com `dry_run`). Linhas que já estão no workspace são puladas, então dá para
    reenviar a planilha sem duplicar nada. O arquivo em si não é guardado; a importação
    fica no histórico (`GET /planning/imports`) e pode ser desfeita.
    """
    ensure_not_demo(ws.user, DEMO_IMPORT)
    if get_settings().rate_limit_enabled:
        rate_limits.hit(db, rate_limits.IMPORT_PER_USER, str(ws.user.id))
    content = file.file.read(imports.MAX_FILE_BYTES + 1)
    result = planning_import.import_spreadsheet(db, ws.id, ws.user.id, content, dry_run=dry_run)
    if not dry_run and result.new_entries:
        response.status_code = status.HTTP_201_CREATED
    return result


@router.get("/imports", response_model=list[PlanningImportRead])
def list_imports(db: DbSession, ws: CurrentWorkspace) -> list[PlanningImportRead]:
    """Importações da planilha neste workspace, da mais recente para a mais antiga."""
    return planning_import.list_imports(db, ws.id)


@router.delete("/imports/{import_id}", response_model=PlanningImportUndone)
def undo_import(import_id: int, db: DbSession, ws: EditorWorkspace) -> PlanningImportUndone:
    """Desfaz uma importação da planilha: apaga os lançamentos que ela criou, inclusive os
    que já foram editados ou marcados como pagos. Os lançados à mão não mudam."""
    deleted = planning_import.undo_import(db, ws.id, import_id)
    return PlanningImportUndone(deleted_entries=deleted)
