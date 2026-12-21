from decimal import Decimal

import api_client
import httpx
import pytest
from api_client import ApiError, FinTrackClient
from formatting import brl, percent


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1234.5", "R$ 1.234,50"), (Decimal("-0.5"), "-R$ 0,50"), (1000000, "R$ 1.000.000,00")],
)
def test_brl(value: object, expected: str) -> None:
    assert brl(value) == expected  # type: ignore[arg-type]


def test_percent() -> None:
    assert percent(57.83) == "57,8%"
    assert percent(None) == "-"


def test_connection_error_becomes_api_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object, **__: object) -> httpx.Response:
        raise httpx.ConnectError("recusada")

    monkeypatch.setattr(api_client.httpx, "request", boom)

    with pytest.raises(ApiError) as error:
        FinTrackClient().get("/health")
    assert error.value.status_code == 0
    assert "não foi possível falar com a API" in error.value.detail


def test_non_json_error_uses_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        api_client.httpx, "request", lambda *a, **k: httpx.Response(502, text="Bad Gateway")
    )

    with pytest.raises(ApiError, match="Bad Gateway"):
        FinTrackClient().get("/health")


def test_token_and_url(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake(method: str, url: str, **kwargs: object) -> httpx.Response:
        seen.update(url=url, headers=kwargs["headers"], params=kwargs["params"])
        return httpx.Response(200, json=[])

    monkeypatch.setenv("FINTRACK_API_URL", "http://localhost:8000/")
    monkeypatch.setattr(api_client.httpx, "request", fake)

    FinTrackClient(token="abc").get("/accounts", account_id=None, limit=5)

    assert seen == {
        "url": "http://localhost:8000/accounts",
        "headers": {"Authorization": "Bearer abc"},
        "params": {"limit": 5},
    }
