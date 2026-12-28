"""Envio pelo Resend, com o urlopen trocado por um falso (os testes não usam a rede)."""

import io
import json
import urllib.error
import urllib.request
from typing import Any

import pytest

from app.services.email import Email, EmailError, ResendSender

MESSAGE = Email(to="ana@example.com", subject="Oi", html="<p>Oi</p>", text="Oi", headers={"X": "1"})


class FakeResponse:
    status = 200

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_: object) -> None:
        return None


def test_sends_to_resend_with_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["body"] = json.loads(request.data or b"{}")  # type: ignore[arg-type]
        seen["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    ResendSender(api_key="re_teste", sender="FinTrack <onboarding@resend.dev>").send(MESSAGE)

    assert seen["url"] == "https://api.resend.com/emails"
    assert seen["auth"] == "Bearer re_teste"
    assert seen["timeout"] == 10
    assert seen["body"] == {
        "from": "FinTrack <onboarding@resend.dev>",
        "to": ["ana@example.com"],
        "subject": "Oi",
        "html": "<p>Oi</p>",
        "text": "Oi",
        "headers": {"X": "1"},
    }


def test_provider_refusal_becomes_email_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: urllib.request.Request, timeout: float) -> None:
        body = io.BytesIO(b'{"message":"You can only send testing emails to your own email"}')
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, body)  # type: ignore[arg-type]

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with pytest.raises(EmailError, match=r"403: .*own email") as error:
        ResendSender(api_key="re_teste", sender="x").send(MESSAGE)
    assert error.value.status == 403


def test_network_error_becomes_email_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def offline(request: urllib.request.Request, timeout: float) -> None:
        raise urllib.error.URLError("sem rede")

    monkeypatch.setattr("urllib.request.urlopen", offline)
    with pytest.raises(EmailError, match="não deu para falar com o Resend") as error:
        ResendSender(api_key="re_teste", sender="x").send(MESSAGE)
    assert error.value.status is None
