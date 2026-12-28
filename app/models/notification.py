import datetime as dt

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class NotificationLog(Base):
    """O que já foi avisado a cada pessoa, para o resumo diário não repetir o mesmo aviso.

    `ref_key` diferencia avisos do mesmo item: o vencimento (uma conta adiada volta a ser
    avisada) ou o mês (uma meta estourada é avisada uma vez por mês). Cada canal tem o seu
    registro: um WhatsApp que falhou não impede o e-mail, e vice-versa.
    """

    __tablename__ = "notification_logs"
    __table_args__ = (UniqueConstraint("user_id", "channel", "kind", "ref_id", "ref_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(10), server_default="email")  # email, whatsapp
    kind: Mapped[str] = mapped_column(String(20))  # due_soon, late, budget_exceeded
    ref_id: Mapped[int]
    ref_key: Mapped[str] = mapped_column(String(10))
    sent_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
