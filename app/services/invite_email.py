"""E-mail do convite: leva o link para a pessoa, sem precisar copiar e colar.

O convite vale mesmo quando o e-mail não sai (sem chave do Resend, fora da lista de
permitidos ou recusado pelo provedor): a interface mostra o link para mandar à mão.
"""

import logging
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.models.enums import WorkspaceRole
from app.services.email import Email, EmailError, EmailSender

logger = logging.getLogger(__name__)

ROLE_NAMES = {
    WorkspaceRole.ADMIN: "admin (lança, edita e gerencia membros e convites)",
    WorkspaceRole.EDITOR: "editor (lança e edita)",
    WorkspaceRole.VIEWER: "leitor (só vê)",
}
NO_SENDER = "o envio de e-mail não está configurado; mande o link à mão"
NOT_ALLOWED = (
    "o envio de e-mail está em modo de teste e este endereço não recebe; mande o link à mão"
)
LOCAL_TZ = ZoneInfo("America/Sao_Paulo")


def invite_link(token: str) -> str:
    return f"{get_settings().public_app_url}/?convite={token}"


def render(
    *,
    to: str,
    token: str,
    workspace: str,
    inviter: str | None,
    role: WorkspaceRole,
    expires_at: datetime,
) -> Email:
    link = invite_link(token)
    who = inviter or "Alguém"
    until = expires_at.astimezone(LOCAL_TZ).strftime("%d/%m/%Y")
    role_name = ROLE_NAMES.get(role, role.value)
    text = "\n".join(
        [
            "Olá.",
            "",
            f'{who} convidou você para o workspace "{workspace}" no FinTrack, como {role_name}.',
            "",
            f"Aceitar o convite: {link}",
            "",
            f"Entre (ou crie a conta) com este e-mail, {to}. O link vale até {until}, uma vez só.",
            "Se você não esperava este convite, é só ignorar.",
        ]
    )
    html = (
        "<div style='font-family:Arial,sans-serif;font-size:15px;line-height:1.5;"
        "color:#111827;max-width:560px'>"
        "<p>Olá.</p>"
        f"<p><strong>{escape(who)}</strong> convidou você para o workspace "
        f"<strong>{escape(workspace)}</strong> no FinTrack, como {escape(role_name)}.</p>"
        f"<p><a href='{escape(link)}' style='display:inline-block;background:#1E40AF;"
        "color:#fff;padding:10px 16px;border-radius:6px;text-decoration:none'>"
        "Aceitar o convite</a></p>"
        f"<p>Entre (ou crie a conta) com este e-mail, {escape(to)}. O link vale até "
        f"{until}, uma vez só.</p>"
        "<p style='color:#6B7280;font-size:13px'>Se você não esperava este convite, é só "
        "ignorar.</p></div>"
    )
    return Email(
        to=to,
        subject=f'{who} convidou você para "{workspace}" no FinTrack',
        html=html,
        text=text,
    )


def can_send_to(email: str) -> bool:
    allowlist = get_settings().email_allowlist_set
    return not allowlist or email.lower() in allowlist


def send(sender: EmailSender | None, email: Email) -> str | None:
    """Manda o convite; devolve None quando saiu, ou o motivo de não ter saído."""
    if sender is None:
        return NO_SENDER
    if not can_send_to(email.to):
        return NOT_ALLOWED
    try:
        sender.send(email)
    except EmailError as exc:
        logger.warning("convite por e-mail não saiu: %s", exc)
        return f"o e-mail não saiu ({provider_reason(exc)}); mande o link à mão"
    return None


def provider_reason(exc: EmailError) -> str:
    if exc.status == 429:
        return "o provedor recebeu pedidos demais agora"
    if exc.status in (401, 403):
        return "o provedor recusou o envio para este endereço"
    if exc.status is None:
        return "não deu para falar com o provedor"
    return f"o provedor recusou o envio, código {exc.status}"
