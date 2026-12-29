"""Clientes do WhatsApp (CallMeBot e Cloud API da Meta): o pedido enviado, regras e erros."""

import io
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import pytest

from app.api.routes.notifications import get_whatsapp_sender
from app.core.config import get_settings
from app.services.whatsapp import (
    MAX_PARAM,
    CallMeBotSender,
    MetaSender,
    WhatsAppError,
    WhatsAppMessage,
    clean_param,
    normalize_number,
)

MESSAGE = WhatsAppMessage(
    to="5511999990000",
    text="*FinTrack*: 1 a vencer\n• Internet R$ 100,00",
    params=("Ana", "1 a vencer. Internet R$ 100,00"),
)


def sender(template: str = "fintrack_resumo") -> MetaSender:
    return MetaSender(
        token="token-de-teste", phone_number_id="123", template=template, language="pt_BR"
    )


class Response:
    status = 200

    def __init__(self, body: str = "") -> None:
        self.body = body

    def read(self) -> bytes:
        return self.body.encode()

    def __enter__(self) -> "Response":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_sends_the_template_with_the_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> Response:
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["body"] = json.loads(request.data)  # type: ignore[arg-type]
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    sender().send(MESSAGE)
    assert seen["url"] == "https://graph.facebook.com/v23.0/123/messages"
    assert seen["auth"] == "Bearer token-de-teste"
    assert seen["body"] == {
        "messaging_product": "whatsapp",
        "to": "5511999990000",
        "type": "template",
        "template": {
            "name": "fintrack_resumo",
            "language": {"code": "pt_BR"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": "Ana"},
                        {"type": "text", "text": "1 a vencer. Internet R$ 100,00"},
                    ],
                }
            ],
        },
    }


def test_hello_world_goes_without_variables() -> None:
    template = sender("hello_world").payload(MESSAGE)["template"]
    assert template == {"name": "hello_world", "language": {"code": "en_US"}}


def test_meta_refusal_keeps_the_status(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: urllib.request.Request, timeout: float) -> None:
        body = io.BytesIO(b'{"error":{"code":131030,"message":"Recipient not in allowed list"}}')
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, body)  # type: ignore[arg-type]

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with pytest.raises(WhatsAppError, match="131030") as error:
        sender().send(MESSAGE)
    assert error.value.status == 400


def test_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def offline(request: urllib.request.Request, timeout: float) -> None:
        raise urllib.error.URLError("sem rede")

    monkeypatch.setattr("urllib.request.urlopen", offline)
    with pytest.raises(WhatsAppError, match="não deu para falar com a Meta") as error:
        sender().send(MESSAGE)
    assert error.value.status is None


def test_params_follow_meta_rules() -> None:
    assert clean_param("linha 1\nlinha\t2      fim ") == "linha 1 linha 2 fim"
    long = clean_param("x" * 2000)
    assert len(long) == MAX_PARAM
    assert long.endswith("…")


@pytest.mark.parametrize("raw", ["", "12345", "+55", "1" * 16])
def test_invalid_numbers(raw: str) -> None:
    with pytest.raises(ValueError, match="DDD"):
        normalize_number(raw)


# --- CallMeBot -------------------------------------------------------------------------


def test_callmebot_gets_the_whole_text(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> Response:
        seen["url"] = request.full_url
        seen["method"] = request.get_method()
        return Response("Message queued. You will receive it in a few seconds.")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    CallMeBotSender(apikey="chave-de-teste").send(MESSAGE)
    url = urllib.parse.urlsplit(seen["url"])
    assert (url.scheme, url.netloc, url.path) == ("https", "api.callmebot.com", "/whatsapp.php")
    assert urllib.parse.parse_qs(url.query) == {
        "phone": ["+5511999990000"],
        "text": ["*FinTrack*: 1 a vencer\n• Internet R$ 100,00"],
        "apikey": ["chave-de-teste"],
    }
    assert seen["method"] == "GET"


def test_callmebot_error_page_is_an_error_without_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(request: urllib.request.Request, timeout: float) -> Response:
        return Response("<p><b>APIKey is invalid.</b> Please check the key</p>")

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with pytest.raises(WhatsAppError, match="APIKey is invalid") as error:
        CallMeBotSender(apikey="chave-secreta").send(MESSAGE)
    assert "chave-secreta" not in str(error.value)
    assert error.value.hint is not None
    assert "mesmo que ativou o CallMeBot" in error.value.hint


def test_callmebot_http_and_network_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(request: urllib.request.Request, timeout: float) -> None:
        raise urllib.error.HTTPError(request.full_url, 503, "Unavailable", {}, io.BytesIO())  # type: ignore[arg-type]

    monkeypatch.setattr("urllib.request.urlopen", down)
    with pytest.raises(WhatsAppError) as error:
        CallMeBotSender(apikey="chave-secreta").send(MESSAGE)
    assert error.value.status == 503
    assert "chave-secreta" not in str(error.value)

    def offline(request: urllib.request.Request, timeout: float) -> None:
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr("urllib.request.urlopen", offline)
    with pytest.raises(WhatsAppError, match="não deu para falar com o CallMeBot") as error:
        CallMeBotSender(apikey="chave-secreta").send(MESSAGE)
    assert error.value.status is None


def test_provider_comes_from_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "whatsapp_provider", "callmebot")
    monkeypatch.setattr(settings, "callmebot_apikey", None)
    assert get_whatsapp_sender() is None
    monkeypatch.setattr(settings, "callmebot_apikey", "chave")
    assert isinstance(get_whatsapp_sender(), CallMeBotSender)

    monkeypatch.setattr(settings, "whatsapp_provider", "meta")
    monkeypatch.setattr(settings, "whatsapp_token", None)
    assert get_whatsapp_sender() is None
    monkeypatch.setattr(settings, "whatsapp_token", "token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "123")
    assert isinstance(get_whatsapp_sender(), MetaSender)
