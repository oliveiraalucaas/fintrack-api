from pydantic import BaseModel, Field


class SystemStats(BaseModel):
    """Totais do sistema inteiro, sem a demo pública. Só contagens: nada de nomes, e-mails,
    descrições ou valores de ninguém."""

    users: int = Field(description="Contas")
    new_users_30d: int = Field(description="Contas criadas nos últimos 30 dias")
    workspaces: int
    shared_workspaces: int = Field(description="Workspaces com duas ou mais pessoas")
    planned_entries: int = Field(description="Lançamentos do planejamento")
    transactions: int
    planning_imports: int = Field(description="Importações da planilha no planejamento")
    statement_imports: int = Field(description="Importações de extrato")
