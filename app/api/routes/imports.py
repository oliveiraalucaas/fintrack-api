from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile, status
from pydantic import BaseModel

from app.api.deps import CurrentWorkspace, DbSession, EditorWorkspace
from app.core.config import get_settings
from app.schemas.statement_import import StatementImportRead, StatementImportResult
from app.services import imports
from app.services import rate_limit as rate_limits
from app.services.importers import ImportFormat

router = APIRouter(prefix="/imports", tags=["imports"])


class UndoResult(BaseModel):
    deleted_transactions: int


@router.post("", response_model=StatementImportResult, status_code=status.HTTP_201_CREATED)
def import_statement(
    db: DbSession,
    ws: EditorWorkspace,
    file: Annotated[UploadFile, File(description="Extrato em CSV ou OFX (até 2 MB)")],
    account_id: Annotated[int, Form(description="Conta que recebe as transações")],
    format: Annotated[
        ImportFormat | None, Form(description="Opcional: o formato é detectado sozinho")
    ] = None,
) -> StatementImportResult:
    """Importa um extrato bancário.

    Formatos aceitos: CSV da conta Nubank, CSV da fatura do cartão Nubank, OFX e CSV
    genérico (colunas de data, descrição e valor). Linhas já importadas antes são ignoradas,
    então dá para reenviar o mesmo arquivo sem duplicar nada.
    """
    if get_settings().rate_limit_enabled:
        rate_limits.hit(db, rate_limits.IMPORT_PER_USER, str(ws.user.id))
    content = file.file.read(imports.MAX_FILE_BYTES + 1)
    return imports.import_statement(
        db, ws.id, ws.user.id, account_id, file.filename or "extrato", content, format
    )


@router.get("", response_model=list[StatementImportRead])
def list_imports(db: DbSession, ws: CurrentWorkspace) -> list[StatementImportRead]:
    """Histórico de importações, da mais recente para a mais antiga."""
    return [StatementImportRead.model_validate(i) for i in imports.list_imports(db, ws.id)]


@router.delete("/{import_id}", response_model=UndoResult)
def undo_import(import_id: int, db: DbSession, ws: EditorWorkspace) -> UndoResult:
    """Desfaz uma importação: apaga as transações que ela criou."""
    return UndoResult(deleted_transactions=imports.undo_import(db, ws.id, import_id))
