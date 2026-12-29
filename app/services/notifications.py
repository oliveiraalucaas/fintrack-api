"""Resumo diário por e-mail e WhatsApp: contas a vencer, contas atrasadas e metas estouradas.

Roda uma vez por dia (Vercel Cron). Cada aviso é registrado em `notification_logs`, então
rodar de novo no mesmo dia não manda nada repetido, e um envio que falhou volta na rodada
seguinte (só o que foi enviado é registrado). Cada canal tem o seu registro.
"""

import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from html import escape
from zoneinfo import ZoneInfo

import jwt
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.demo import demo_emails
from app.models.enums import PlannedKind, PlannedStatus
from app.models.notification import NotificationLog
from app.models.planned_entry import PlannedEntry
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.services import budgets
from app.services.email import Email, EmailError, EmailSender
from app.services.whatsapp import WhatsAppError, WhatsAppMessage, WhatsAppSender

logger = logging.getLogger(__name__)
TIMEZONE = ZoneInfo("America/Sao_Paulo")
DAYS_AHEAD_RANGE = range(1, 8)
# contas atrasadas há mais tempo que isso não entram (uma planilha antiga importada não
# viraria uma lista enorme de "atrasadas")
LATE_LOOKBACK = dt.timedelta(days=30)
UNSUBSCRIBE_TYPE = "unsubscribe"
EMAIL, WHATSAPP = "email", "whatsapp"


def local_today(now: dt.datetime) -> dt.date:
    return now.astimezone(TIMEZONE).date()


@dataclass(frozen=True)
class Bill:
    id: int
    description: str
    amount: Decimal
    due_date: dt.date
    workspace: str
    late: bool

    @property
    def kind(self) -> str:
        return "late" if self.late else "due_soon"

    @property
    def ref_key(self) -> str:
        return self.due_date.isoformat()


@dataclass(frozen=True)
class OverBudget:
    id: int
    category: str
    spent: Decimal
    limit: Decimal
    month: str
    workspace: str

    kind = "budget_exceeded"

    @property
    def ref_key(self) -> str:
        return self.month


@dataclass
class Digest:
    bills: list[Bill] = field(default_factory=list)
    budgets: list[OverBudget] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.bills and not self.budgets

    @property
    def items(self) -> list[Bill | OverBudget]:
        return [*self.bills, *self.budgets]


@dataclass
class ChannelResult:
    sent: int = 0
    nothing_new: int = 0
    failed: int = 0


@dataclass
class RunResult:
    checked: int = 0
    not_allowed: int = 0
    email: ChannelResult = field(default_factory=ChannelResult)
    whatsapp: ChannelResult = field(default_factory=ChannelResult)


def _already_sent(db: Session, user_id: int, channel: str) -> set[tuple[str, int, str]]:
    rows = db.execute(
        select(NotificationLog.kind, NotificationLog.ref_id, NotificationLog.ref_key).where(
            NotificationLog.user_id == user_id, NotificationLog.channel == channel
        )
    )
    return {(kind, ref_id, ref_key) for kind, ref_id, ref_key in rows}


def build_digest(
    db: Session, user: User, today: dt.date, *, channel: str = EMAIL, only_new: bool = True
) -> Digest:
    """O que avisar hoje, em todos os workspaces da pessoa, pelo canal. `only_new=False`
    mostra tudo, mesmo o que já foi avisado (envio de teste)."""
    memberships = db.execute(
        select(Workspace.id, Workspace.name)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user.id)
        .order_by(Workspace.name)
    ).all()
    names = dict(memberships)
    if not names:
        return Digest()
    sent = _already_sent(db, user.id, channel) if only_new else set()
    digest = Digest()

    entries = db.scalars(
        select(PlannedEntry)
        .where(
            PlannedEntry.workspace_id.in_(names),
            PlannedEntry.kind == PlannedKind.EXPENSE,
            PlannedEntry.status == PlannedStatus.PENDING,
            PlannedEntry.due_date >= today - LATE_LOOKBACK,
            PlannedEntry.due_date <= today + dt.timedelta(days=user.notify_days_ahead),
        )
        .order_by(PlannedEntry.due_date, PlannedEntry.id)
    )
    for entry in entries:
        bill = Bill(
            id=entry.id,
            description=entry.description,
            amount=entry.actual_amount or entry.expected_amount,
            due_date=entry.due_date,
            workspace=names[entry.workspace_id],
            late=entry.due_date < today,
        )
        if (bill.kind, bill.id, bill.ref_key) not in sent:
            digest.bills.append(bill)

    month = today.strftime("%Y-%m")
    for workspace_id, workspace_name in memberships:
        for status in budgets.status_report(db, workspace_id, month).budgets:
            if status.status != "exceeded":
                continue
            over = OverBudget(
                id=status.budget_id,
                category=status.category_name,
                spent=status.spent,
                limit=status.monthly_limit,
                month=month,
                workspace=workspace_name,
            )
            if (over.kind, over.id, over.ref_key) not in sent:
                digest.budgets.append(over)
    return digest


def mark_sent(db: Session, user_id: int, digest: Digest, channel: str = EMAIL) -> None:
    if digest.empty:
        return
    db.execute(
        insert(NotificationLog)
        .values(
            [
                {
                    "user_id": user_id,
                    "channel": channel,
                    "kind": i.kind,
                    "ref_id": i.id,
                    "ref_key": i.ref_key,
                }
                for i in digest.items
            ]
        )
        .on_conflict_do_nothing()
    )


# ------------------------------------------------------------------ e-mail


def brl(value: Decimal) -> str:
    text = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text}"


def _when(bill: Bill, today: dt.date) -> str:
    days = (bill.due_date - today).days
    date = bill.due_date.strftime("%d/%m")
    if days < 0:
        return f"atrasada desde {date}"
    if days == 0:
        return "vence hoje"
    if days == 1:
        return "vence amanhã"
    return f"vence em {days} dias ({date})"


def unsubscribe_token(user_id: int) -> str:
    settings = get_settings()
    payload = {"sub": str(user_id), "type": UNSUBSCRIBE_TYPE}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def user_from_unsubscribe_token(db: Session, token: str) -> User | None:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub"]},
        )
    except jwt.PyJWTError:
        return None
    if payload.get("type") != UNSUBSCRIBE_TYPE or not str(payload["sub"]).isdigit():
        return None
    return db.get(User, int(payload["sub"]))


def headline(digest: Digest) -> str:
    """'1 atrasada, 2 a vencer, 1 meta estourada' (ou 'nada pendente')."""
    late = sum(b.late for b in digest.bills)
    soon = len(digest.bills) - late
    parts = []
    if late:
        parts.append(f"{late} atrasada{'s' if late > 1 else ''}")
    if soon:
        parts.append(f"{soon} a vencer")
    if digest.budgets:
        n = len(digest.budgets)
        parts.append(f"{n} meta{'s' if n > 1 else ''} estourada{'s' if n > 1 else ''}")
    return ", ".join(parts) if parts else "nada pendente"


def render(user: User, digest: Digest, today: dt.date, *, test: bool = False) -> Email:
    settings = get_settings()
    unsubscribe = (
        f"{settings.public_api_url}/notifications/unsubscribe?token={unsubscribe_token(user.id)}"
    )
    app_url = f"{settings.public_app_url}/hoje"
    subject = "FinTrack: " + headline(digest)
    if test:
        subject = "[teste] " + subject
    show_workspace = len({i.workspace for i in digest.items}) > 1

    def where(workspace: str) -> str:
        return f" · {workspace}" if show_workspace else ""

    text_lines = [f"Olá, {user.full_name}.", ""]
    html_items: list[str] = []
    if digest.bills:
        text_lines.append("Contas a pagar:")
        html_items.append("<h3 style='margin:16px 0 8px'>Contas a pagar</h3><ul>")
        for bill in digest.bills:
            when = _when(bill, today)
            text_lines.append(
                f"- {bill.description}: {brl(bill.amount)}, {when}{where(bill.workspace)}"
            )
            color = "#B91C1C" if bill.late else "#374151"
            html_items.append(
                f"<li><strong>{escape(bill.description)}</strong> · {brl(bill.amount)} · "
                f"<span style='color:{color}'>{escape(when)}</span>"
                f"{escape(where(bill.workspace))}</li>"
            )
        html_items.append("</ul>")
        text_lines.append("")
    if digest.budgets:
        text_lines.append("Metas estouradas neste mês:")
        html_items.append("<h3 style='margin:16px 0 8px'>Metas estouradas neste mês</h3><ul>")
        for over in digest.budgets:
            line = f"{brl(over.spent)} de {brl(over.limit)}"
            text_lines.append(f"- {over.category}: {line}{where(over.workspace)}")
            html_items.append(
                f"<li><strong>{escape(over.category)}</strong> · {line}"
                f"{escape(where(over.workspace))}</li>"
            )
        html_items.append("</ul>")
        text_lines.append("")
    if digest.empty:
        text_lines += ["Nada pendente por enquanto.", ""]
        html_items.append("<p>Nada pendente por enquanto.</p>")
    text_lines += [
        f"Abrir o FinTrack: {app_url}",
        "",
        "Você recebe este resumo porque ligou os avisos em Configurações > Minha conta.",
        f"Para parar de receber: {unsubscribe}",
    ]
    html = (
        "<div style='font-family:Arial,sans-serif;font-size:15px;line-height:1.5;"
        "color:#111827;max-width:560px'>"
        f"<p>Olá, {escape(user.full_name)}.</p>{''.join(html_items)}"
        f"<p><a href='{app_url}' style='display:inline-block;background:#1E40AF;color:#fff;"
        "padding:10px 16px;border-radius:6px;text-decoration:none'>Abrir o FinTrack</a></p>"
        "<p style='color:#6B7280;font-size:13px'>Você recebe este resumo porque ligou os "
        "avisos em Configurações &gt; Minha conta. "
        f"<a href='{unsubscribe}' style='color:#6B7280'>Parar de receber</a></p></div>"
    )
    return Email(
        to=user.email,
        subject=subject,
        html=html,
        text="\n".join(text_lines),
        headers={
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )


def render_whatsapp(
    user: User, digest: Digest, today: dt.date, *, test: bool = False
) -> WhatsAppMessage:
    """A mensagem inteira, com uma linha por item (CallMeBot), e as duas variáveis do modelo
    `fintrack_resumo` da Meta: o primeiro nome e o resumo numa linha só (a Meta não aceita
    quebra de linha dentro de uma variável)."""
    if user.whatsapp_number is None:  # pragma: no cover - quem chama confere antes
        raise ValueError("sem número de WhatsApp")
    show_workspace = len({i.workspace for i in digest.items}) > 1

    def where(workspace: str) -> str:
        return f", {workspace}" if show_workspace else ""

    bills = [
        f"{b.description} {brl(b.amount)} ({_when(b, today)}{where(b.workspace)})"
        for b in digest.bills
    ]
    over = [
        f"{o.category} {brl(o.spent)} de {brl(o.limit)}{where(o.workspace)}" for o in digest.budgets
    ]
    prefix = "[teste] " if test else ""
    first_name = user.full_name.split()[0] if user.full_name.strip() else "tudo bem"

    lines = [f"{prefix}*FinTrack*: {headline(digest)}"]
    if bills:
        lines += ["", "*Contas a pagar*", *(f"• {line}" for line in bills)]
    if over:
        lines += ["", "*Metas estouradas neste mês*", *(f"• {line}" for line in over)]
    lines += ["", f"Abrir o FinTrack: {get_settings().public_app_url}/hoje"]

    summary = prefix + headline(digest)
    items = bills + [f"meta {line}" for line in over]
    if items:
        summary += ". " + "; ".join(items)
    return WhatsAppMessage(
        to=user.whatsapp_number, text="\n".join(lines), params=(first_name, summary)
    )


def can_receive(user: User) -> bool:
    """A demo nunca recebe; com a lista de permitidos, só quem está nela."""
    allowlist = get_settings().email_allowlist_set
    if user.email.lower() in demo_emails():
        return False
    return not allowlist or user.email.lower() in allowlist


def _deliver(
    db: Session,
    user: User,
    today: dt.date,
    channel: str,
    send: Callable[[User, Digest], None],
    result: ChannelResult,
) -> None:
    digest = build_digest(db, user, today, channel=channel)
    if digest.empty:
        result.nothing_new += 1
        return
    try:
        send(user, digest)
    except (EmailError, WhatsAppError) as exc:
        logger.warning("resumo diário (%s) do usuário %s falhou: %s", channel, user.id, exc)
        result.failed += 1  # nada registrado: tenta de novo na próxima rodada
        return
    mark_sent(db, user.id, digest, channel)
    db.commit()
    result.sent += 1


def run(
    db: Session,
    now: dt.datetime,
    *,
    email: EmailSender | None,
    whatsapp: WhatsAppSender | None,
) -> RunResult:
    """Uma rodada do resumo diário para quem ligou os avisos, em cada canal configurado."""
    today = local_today(now)
    result = RunResult()
    # (canal, quem quer por ele, como enviar, onde contar)
    channels: list[
        tuple[str, Callable[[User], bool], Callable[[User, Digest], None], ChannelResult]
    ] = []
    if email is not None:
        mail = email

        def by_email(user: User, digest: Digest) -> None:
            mail.send(render(user, digest, today))

        channels.append((EMAIL, lambda u: u.notify_email, by_email, result.email))
    if whatsapp is not None:
        chat = whatsapp

        def by_whatsapp(user: User, digest: Digest) -> None:
            chat.send(render_whatsapp(user, digest, today))

        channels.append(
            (
                WHATSAPP,
                lambda u: u.notify_whatsapp and u.whatsapp_number is not None,
                by_whatsapp,
                result.whatsapp,
            )
        )
    if not channels:
        return result
    users = db.scalars(
        select(User)
        .where(
            or_(User.notify_email.is_(True), User.notify_whatsapp.is_(True)),
            User.is_active.is_(True),
        )
        .order_by(User.id)
    ).all()
    for user in users:
        wants = [c for c in channels if c[1](user)]
        if not wants:
            continue  # ligou só o canal que não está configurado
        result.checked += 1
        if not can_receive(user):
            result.not_allowed += 1
            continue
        for channel, _, send, counts in wants:
            _deliver(db, user, today, channel, send, counts)
    return result


def send_test(db: Session, user: User, sender: EmailSender, now: dt.datetime) -> Digest:
    """Manda agora o resumo com tudo o que está pendente, sem marcar nada como avisado."""
    today = local_today(now)
    digest = build_digest(db, user, today, only_new=False)
    sender.send(render(user, digest, today, test=True))
    return digest


def send_test_whatsapp(db: Session, user: User, sender: WhatsAppSender, now: dt.datetime) -> Digest:
    """O mesmo do e-mail de teste, pelo WhatsApp."""
    today = local_today(now)
    digest = build_digest(db, user, today, channel=WHATSAPP, only_new=False)
    sender.send(render_whatsapp(user, digest, today, test=True))
    return digest
