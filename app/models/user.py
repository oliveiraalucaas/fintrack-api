from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, String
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
