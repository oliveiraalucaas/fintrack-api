"""Envio pelo WhatsApp, atrás de um protocolo para os testes. Dois provedores:

- **CallMeBot** (padrão): serviço gratuito que manda mensagens só para o próprio dono da
  chave. A pessoa ativa mandando uma mensagem para o robô e recebe a chave pelo WhatsApp.
  É o jeito mais simples para um projeto de portfólio que avisa só o dono.
- **Cloud API da Meta** (guardada para uma possível retomada): a API oficial. Fora da
  janela de 24 horas de conversa, a Meta só aceita *modelos* de mensagem aprovados: o texto
  fica cadastrado lá e a API manda só os valores das variáveis ({{1}}, {{2}}...).
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

CALLMEBOT_URL = "https://api.callmebot.com/whatsapp.php"
GRAPH_URL = "https://graph.facebook.com"
# o modelo pronto que todo número de teste tem: serve para conferir a ligação
HELLO_WORLD = "hello_world"
# limites da Meta para o valor de uma variável: sem quebra de linha nem tabulação, no
# máximo 4 espaços seguidos; o corpo inteiro tem até 1024 caracteres
MAX_PARAM = 700


@dataclass(frozen=True)
class WhatsAppMessage:
    to: str  # só dígitos, com o código do país
    text: str  # a mensagem inteira (CallMeBot)
    params: tuple[str, ...] = ()  # as variáveis do modelo (Meta)


class WhatsAppError(Exception):
    """O provedor recusou ou não respondeu: o aviso fica para a próxima rodada.

    `hint` é a explicação para a pessoa, quando o provedor dá uma.
    """

    def __init__(self, message: str, status: int | None = None, hint: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.hint = hint


class WhatsAppSender(Protocol):
    def send(self, message: WhatsAppMessage) -> None: ...


def clean_param(text: str) -> str:
    """Deixa o texto dentro das regras da Meta para variáveis de modelo."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_PARAM:
        text = text[: MAX_PARAM - 1].rstrip() + "…"
    return text


def normalize_number(raw: str) -> str:
    """'(11) 99999-0000' ou '+55 11 99999-0000' viram '5511999990000'.

    Sem o '+', um número de 10 ou 11 dígitos é tido como brasileiro (DDD + número).
    """
    digits = re.sub(r"\D", "", raw)
    if not raw.strip().startswith("+") and len(digits) in (10, 11):
        digits = "55" + digits
    if not 11 <= len(digits) <= 15:  # E.164: até 15 dígitos com o código do país
        raise ValueError("número de WhatsApp inválido: use o DDD, como (11) 99999-0000")
    return digits


CALLMEBOT_HINT = (
    "o CallMeBot recusou a mensagem: confira se a chave está certa e se o número salvo é o "
    "mesmo que ativou o CallMeBot"
)
# o CallMeBot responde 200 com uma página de texto; erro vem escrito nela
CALLMEBOT_FAILED = re.compile(r"\b(error|invalid)\b", re.IGNORECASE)


@dataclass
class CallMeBotSender:
    apikey: str
    timeout: float = 15

    def send(self, message: WhatsAppMessage) -> None:
        query = urllib.parse.urlencode(
            {"phone": f"+{message.to}", "text": message.text, "apikey": self.apikey}
        )
        request = urllib.request.Request(  # noqa: S310 - URL fixa, https
            f"{CALLMEBOT_URL}?{query}", headers={"User-Agent": "fintrack-api"}
        )
        # a chave vai na URL: nenhuma mensagem de erro abaixo inclui a URL
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - URL fixa, https
                body = response.read().decode(errors="replace")
        except urllib.error.HTTPError as exc:
            raise WhatsAppError(
                f"o CallMeBot respondeu {exc.code}", exc.code, CALLMEBOT_HINT
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            # URLError mostra só o motivo (ex.: timeout), não a URL com a chave
            raise WhatsAppError(f"não deu para falar com o CallMeBot: {exc}") from exc
        if CALLMEBOT_FAILED.search(body):
            detail = re.sub(r"<[^>]+>", " ", body)
            detail = re.sub(r"\s+", " ", detail).strip()[:200]
            raise WhatsAppError(f"o CallMeBot recusou: {detail}", 200, CALLMEBOT_HINT)


@dataclass
class MetaSender:
    token: str
    phone_number_id: str
    template: str
    language: str
    api_version: str = "v23.0"
    timeout: float = 10

    def payload(self, message: WhatsAppMessage) -> dict[str, object]:
        template: dict[str, object] = {"name": self.template}
        if self.template == HELLO_WORLD:
            template["language"] = {"code": "en_US"}  # o modelo pronto não leva variáveis
        else:
            template["language"] = {"code": self.language}
            template["components"] = [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": clean_param(p)} for p in message.params
                    ],
                }
            ]
        return {
            "messaging_product": "whatsapp",
            "to": message.to,
            "type": "template",
            "template": template,
        }

    def send(self, message: WhatsAppMessage) -> None:
        url = f"{GRAPH_URL}/{self.api_version}/{self.phone_number_id}/messages"
        request = urllib.request.Request(  # noqa: S310 - URL fixa, https
            url,
            data=json.dumps(self.payload(message)).encode(),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "fintrack-api",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - URL fixa, https
                if response.status >= 300:  # pragma: no cover - urlopen já levanta HTTPError
                    raise WhatsAppError(f"a Meta respondeu {response.status}", response.status)
        except urllib.error.HTTPError as exc:
            # o corpo traz o código de erro da Meta (ex.: 131030, número fora da lista de teste)
            detail = exc.read().decode(errors="replace")[:400]
            raise WhatsAppError(f"a Meta respondeu {exc.code}: {detail}", exc.code) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise WhatsAppError(f"não deu para falar com a Meta: {exc}") from exc
