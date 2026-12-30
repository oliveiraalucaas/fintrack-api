"""Layout do Painel guardado por pessoa (vale em qualquer aparelho)."""

from typing import Any, get_args

from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.dashboard import (
    DEFAULT_CARDS,
    DEFAULT_METRICS,
    MAX_METRICS,
    DashboardCard,
    DashboardLayout,
    DashboardLayoutRead,
    DashboardMetric,
)


def _known(saved: Any, allowed: tuple[str, ...]) -> list[Any]:
    """Só os itens que ainda existem, sem repetir: um quadro removido do app não quebra o
    layout de quem o tinha escolhido."""
    if not isinstance(saved, list):
        return []
    return list(dict.fromkeys(item for item in saved if item in allowed))


def get_layout(user: User) -> DashboardLayoutRead:
    saved = user.dashboard_layout
    if not isinstance(saved, dict):
        return DashboardLayoutRead(cards=DEFAULT_CARDS, metrics=DEFAULT_METRICS, customized=False)
    metrics = _known(saved.get("metrics"), get_args(DashboardMetric))[:MAX_METRICS]
    return DashboardLayoutRead(
        cards=_known(saved.get("cards"), get_args(DashboardCard)),
        metrics=metrics or DEFAULT_METRICS,
        customized=True,
    )


def save_layout(db: Session, user: User, layout: DashboardLayout) -> DashboardLayoutRead:
    user.dashboard_layout = layout.model_dump()
    db.commit()
    return get_layout(user)


def reset_layout(db: Session, user: User) -> DashboardLayoutRead:
    user.dashboard_layout = None
    db.commit()
    return get_layout(user)
