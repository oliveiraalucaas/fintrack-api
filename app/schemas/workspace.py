from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, EmailStr, Field, StringConstraints, field_validator

from app.models.enums import WorkspaceRole

WorkspaceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
]


class WorkspaceCreate(BaseModel):
    name: WorkspaceName


class WorkspaceUpdate(BaseModel):
    name: WorkspaceName


class WorkspaceRead(BaseModel):
    id: int
    name: str
    role: WorkspaceRole
    is_default: bool
    created_at: datetime


class _GrantedRole(BaseModel):
    """Papel dado por convite ou mudança de papel: nunca o de dono."""

    role: WorkspaceRole = WorkspaceRole.EDITOR

    @field_validator("role")
    @classmethod
    def _not_owner(cls, value: WorkspaceRole) -> WorkspaceRole:
        if value == WorkspaceRole.OWNER:
            raise ValueError("o dono só muda por transferência de posse")
        return value


class InviteCreate(_GrantedRole):
    email: EmailStr = Field(description="Só a conta com este e-mail consegue aceitar")

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class InviteRead(BaseModel):
    id: int
    email: str
    role: WorkspaceRole
    invited_by_name: str | None
    expires_at: datetime
    created_at: datetime


class InviteCreated(InviteRead):
    token: str = Field(
        description="Vai no link do convite. Aparece só nesta resposta: o banco guarda o hash"
    )
    email_sent: bool = Field(
        default=False, description="O link também foi por e-mail para a pessoa"
    )
    email_note: str | None = Field(
        default=None, description="Por que o e-mail não saiu (o convite vale do mesmo jeito)"
    )


class InviteToken(BaseModel):
    token: str = Field(min_length=20, max_length=128)


class InvitePreview(BaseModel):
    workspace_name: str
    role: WorkspaceRole
    invited_by_name: str | None
    email: str
    expires_at: datetime


class PendingInvite(BaseModel):
    """Convite esperando a conta logada, achado pelo e-mail (sem precisar do link)."""

    id: int
    workspace_name: str
    role: WorkspaceRole
    invited_by_name: str | None
    expires_at: datetime


class MemberRead(BaseModel):
    user_id: int
    full_name: str
    email: str
    role: WorkspaceRole
    joined_at: datetime


class MemberUpdate(_GrantedRole):
    role: WorkspaceRole


class OwnershipTransfer(BaseModel):
    user_id: int = Field(description="Membro que vira dono; você passa a admin")
