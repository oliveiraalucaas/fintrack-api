"""Administração do sistema: quem administra e os totais gerais (só contagens)."""

import datetime as dt
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.demo import demo_emails
from app.models.planned_entry import PlannedEntry
from app.models.planning_import import PlanningImport
from app.models.statement_import import StatementImport
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.schemas.admin import SystemStats

NEW_USER_DAYS = 30


def is_admin(user: User) -> bool:
    """E-mail em ADMIN_EMAILS, numa conta ligada ao Google e que não é da demo.

    O cadastro com senha não confirma que o e-mail é da pessoa; o Google confirma. Sem essa
    exigência, alguém poderia criar uma conta com senha usando o e-mail da administração
    antes dela e ver os totais.
    """
    return (
        user.google_sub is not None
        and user.email not in demo_emails()
        and user.email.lower() in get_settings().admin_email_set
    )


def system_stats(db: Session, now: dt.datetime) -> SystemStats:
    """Totais do sistema, sem as contas da demo pública e os workspaces delas."""
    real_user = User.email.not_in(demo_emails())
    demo_workspaces = select(WorkspaceMember.workspace_id).where(
        WorkspaceMember.user_id.in_(select(User.id).where(~real_user))
    )
    shared = (
        select(WorkspaceMember.workspace_id)
        .group_by(WorkspaceMember.workspace_id)
        .having(func.count() >= 2)
    )

    def count(model: Any, *where: Any) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    def in_real_workspaces(model: Any) -> int:
        return count(model, model.workspace_id.not_in(demo_workspaces))

    since = now - dt.timedelta(days=NEW_USER_DAYS)
    return SystemStats(
        users=count(User, real_user),
        new_users_30d=count(User, real_user, User.created_at >= since),
        workspaces=count(Workspace, Workspace.id.not_in(demo_workspaces)),
        shared_workspaces=count(
            Workspace, Workspace.id.not_in(demo_workspaces), Workspace.id.in_(shared)
        ),
        planned_entries=in_real_workspaces(PlannedEntry),
        transactions=in_real_workspaces(Transaction),
        planning_imports=in_real_workspaces(PlanningImport),
        statement_imports=in_real_workspaces(StatementImport),
    )
