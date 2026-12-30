from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        # toda conta precisa de um jeito de entrar: senha, Google ou os dois
        CheckConstraint(
            "hashed_password IS NOT NULL OR google_sub IS NOT NULL", name="login_method"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    # None em contas criadas pelo Google
    hashed_password: Mapped[str | None] = mapped_column(String(255))
    # identificador estável da conta Google (claim `sub` do ID token)
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True)
    # tokens emitidos antes deste instante são recusados (ex.: ao ligar a conta ao Google)
    tokens_valid_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # resumo diário por e-mail: só para quem ligar (começa desligado)
    notify_email: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # com quantos dias de antecedência avisar das contas a vencer
    notify_days_ahead: Mapped[int] = mapped_column(SmallInteger, default=3, server_default="3")
    # resumo diário pelo WhatsApp (PAUSADO: a API não grava mais; veja services/whatsapp.py)
    notify_whatsapp: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    whatsapp_number: Mapped[str | None] = mapped_column(String(15))
    # quadros e números do Painel que a pessoa escolheu; None = o padrão
    dashboard_layout: Mapped[dict[str, Any] | None] = mapped_column(JSON)
