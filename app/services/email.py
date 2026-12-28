"""Envio de e-mail pelo Resend (https://resend.com), atrás de um protocolo para os testes."""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol

RESEND_URL = "https://api.resend.com/emails"


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    html: str
    text: str
    headers: dict[str, str] = field(default_factory=dict)


class EmailError(Exception):
    """O provedor recusou ou não respondeu: o aviso fica para a próxima rodada.

    `status` é o código HTTP do provedor (None quando nem deu para falar com ele).
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class EmailSender(Protocol):
    def send(self, email: Email) -> None: ...


@dataclass
class ResendSender:
    api_key: str
    sender: str
    timeout: float = 10

    def send(self, email: Email) -> None:
        body = {
            "from": self.sender,
            "to": [email.to],
            "subject": email.subject,
            "html": email.html,
            "text": email.text,
            "headers": email.headers,
        }
        request = urllib.request.Request(
            RESEND_URL,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "fintrack-api",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - URL fixa, https
                if response.status >= 300:  # pragma: no cover - urlopen já levanta HTTPError
                    raise EmailError(f"o Resend respondeu {response.status}")
        except urllib.error.HTTPError as exc:
            # a mensagem do Resend não traz a chave; o corpo explica o motivo (ex.: domínio)
            detail = exc.read().decode(errors="replace")[:300]
            raise EmailError(f"o Resend respondeu {exc.code}: {detail}", exc.code) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise EmailError(f"não deu para falar com o Resend: {exc}") from exc
