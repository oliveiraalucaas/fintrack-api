"""Resumo diário por e-mail: preferências, e-mail de teste, descadastro e a rodada da Cron.

O WhatsApp está pausado: veja `app/services/whatsapp.py` para religar.
"""

import hmac
import logging
from dataclasses import asdict
from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import HTMLResponse

from app.api.deps import CurrentUser, DbSession, Now, ensure_not_demo
from app.core.config import get_settings
from app.schemas.notification import (
    CronResult,
    NotificationSettings,
    NotificationSettingsRead,
    TestEmailResult,
)
from app.services import notifications
from app.services import rate_limit as rate_limits
from app.services.email import EmailError, EmailSender, ResendSender

router = APIRouter(tags=["notificações"])
logger = logging.getLogger(__name__)

DEMO_NOTIFICATIONS = "a conta demo é pública e não recebe avisos por e-mail"
NOT_ALLOWED = "por enquanto o envio está em modo de teste e este e-mail não recebe"


def get_email_sender() -> EmailSender | None:
    """O Resend, quando a chave está configurada (sobrescrito nos testes)."""
    settings = get_settings()
    if not settings.resend_api_key:
        return None
    return ResendSender(api_key=settings.resend_api_key, sender=settings.email_from)


def provider_error(exc: EmailError) -> str:
    """O motivo do provedor em palavras de gente (o detalhe técnico vai para o log)."""
    if exc.status == 429:
        return "o provedor de e-mail recebeu pedidos demais agora; tente de novo em um minuto"
    if exc.status in (401, 403):
        return (
            "o provedor de e-mail recusou o envio: confira a chave do Resend e se este e-mail "
            "é o mesmo da conta Resend (sem domínio próprio, ele só entrega para esse e-mail)"
        )
    if exc.status is None:
        return "não deu para falar com o provedor de e-mail; tente de novo daqui a pouco"
    return f"o provedor de e-mail recusou o envio (código {exc.status})"


Sender = Annotated[EmailSender | None, Depends(get_email_sender)]


@router.get("/users/me/notifications", response_model=NotificationSettingsRead)
def get_notifications(user: CurrentUser, sender: Sender) -> NotificationSettingsRead:
    """Suas preferências do resumo diário."""
    return NotificationSettingsRead(
        email=user.email,
        email_enabled=user.notify_email,
        days_ahead=user.notify_days_ahead,
        can_receive=notifications.can_receive(user),
        sending_configured=sender is not None,
    )


@router.put("/users/me/notifications", response_model=NotificationSettingsRead)
def update_notifications(
    data: NotificationSettings, db: DbSession, user: CurrentUser, sender: Sender
) -> NotificationSettingsRead:
    """Liga ou desliga o resumo diário e escolhe a antecedência dos avisos."""
    ensure_not_demo(user, DEMO_NOTIFICATIONS)
    user.notify_email = data.email_enabled
    user.notify_days_ahead = data.days_ahead
    db.commit()
    return get_notifications(user, sender)


@router.post("/users/me/notifications/test", response_model=TestEmailResult)
def send_test_email(db: DbSession, user: CurrentUser, sender: Sender, now: Now) -> TestEmailResult:
    """Manda agora, para o seu e-mail, o resumo com tudo o que está pendente (não conta como
    aviso: o resumo diário continua avisando normalmente)."""
    ensure_not_demo(user, DEMO_NOTIFICATIONS)
    if get_settings().rate_limit_enabled:
        rate_limits.hit(db, rate_limits.NOTIFY_TEST_PER_USER, str(user.id))
    if sender is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "envio de e-mail não configurado")
    if not notifications.can_receive(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_ALLOWED)
    try:
        digest = notifications.send_test(db, user, sender, now)
    except EmailError as exc:
        logger.warning("e-mail de teste do usuário %s falhou: %s", user.id, exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, provider_error(exc)) from exc
    return TestEmailResult(to=user.email, bills=len(digest.bills), budgets=len(digest.budgets))


PAGE = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>FinTrack</title>
<style>body{{font-family:system-ui,sans-serif;max-width:32rem;margin:3rem auto;padding:0 1.25rem;
line-height:1.6;color:#1f2937}}a{{color:#1E40AF}}button{{font:inherit;background:#1E40AF;
color:#fff;border:0;border-radius:6px;padding:.6rem 1rem;cursor:pointer}}</style></head><body>
<h1>{title}</h1><p>{text}</p>{extra}
<p><a href="{app_url}">Abrir o FinTrack</a></p></body></html>"""

INVALID = "Este link não vale mais. Desligue os avisos em Configurações &gt; Minha conta."


def _page(title: str, text: str, extra: str = "", status_code: int = 200) -> HTMLResponse:
    html = PAGE.format(title=title, text=text, extra=extra, app_url=get_settings().public_app_url)
    return HTMLResponse(html, status_code=status_code)


@router.get("/notifications/unsubscribe", include_in_schema=False)
def unsubscribe_page(token: str, db: DbSession) -> HTMLResponse:
    """Link "parar de receber" do e-mail: pede a confirmação num botão.

    Não descadastra direto porque leitores de e-mail costumam abrir os links sozinhos para
    checar segurança; só o POST (o botão, ou o descadastro de um clique do Gmail) desliga.
    """
    if notifications.user_from_unsubscribe_token(db, token) is None:
        return _page("Link inválido", INVALID, status_code=404)
    form = (
        f'<form method="post" action="?token={escape(token)}">'
        '<button type="submit">Parar de receber</button></form>'
    )
    return _page(
        "Parar de receber o resumo diário?",
        "Você deixa de receber o e-mail com as contas a vencer e as metas estouradas.",
        form,
    )


@router.post("/notifications/unsubscribe", include_in_schema=False)
def unsubscribe(token: str, db: DbSession) -> HTMLResponse:
    """Desliga o resumo diário (botão da página ou List-Unsubscribe-Post do e-mail)."""
    user = notifications.user_from_unsubscribe_token(db, token)
    if user is None:
        return _page("Link inválido", INVALID, status_code=404)
    user.notify_email = False
    db.commit()
    return _page(
        "Pronto",
        "Você não vai mais receber o resumo diário por e-mail. Dá para ligar de novo em "
        "Configurações &gt; Minha conta.",
    )


@router.get("/cron/notifications", response_model=CronResult, include_in_schema=False)
def run_notifications(
    db: DbSession,
    sender: Sender,
    now: Now,
    authorization: Annotated[str | None, Header()] = None,
) -> CronResult:
    """Rodada diária, chamada pela Vercel Cron com `Authorization: Bearer <CRON_SECRET>`."""
    secret = get_settings().cron_secret
    expected = f"Bearer {secret}"
    if not secret or not authorization or not hmac.compare_digest(authorization, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "não autorizado")
    if sender is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "envio de e-mail não configurado")
    # o WhatsApp está pausado; para religar, passe o sender dele aqui
    result = notifications.run(db, now, email=sender, whatsapp=None)
    return CronResult.model_validate(asdict(result))
