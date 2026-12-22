from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RowErrorRead(BaseModel):
    line: int
    message: str


class StatementImportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    filename: str
    format: str
    total_rows: int
    imported_count: int
    duplicate_count: int
    error_count: int
    created_by_id: int | None = Field(description="Quem lançou (None se a pessoa saiu)")
    created_by_name: str | None
    created_at: datetime


class StatementImportResult(StatementImportRead):
    """Resumo devolvido logo após o upload, com as linhas que não puderam ser lidas."""

    errors: list[RowErrorRead]
