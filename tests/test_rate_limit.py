from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.rate_limit import RateLimitBucket
from app.models.user import User
from app.services import rate_limit as rate_limits
from tests.conftest import DEFAULT_PASSWORD

FIXTURES = Path(__file__).parent / "fixtures"


def login(client: TestClient, password: str = "errada-123", **headers: str) -> int:
    return client.post(
        "/auth/login",
        data={"username": "ana@example.com", "password": password},
        headers=headers,
    ).status_code


def test_login_is_limited_per_ip(client: TestClient, make_user: Callable[..., User]) -> None:
    make_user()
    assert [login(client) for _ in range(10)] == [401] * 10

    response = client.post(
        "/auth/login", data={"username": "ana@example.com", "password": DEFAULT_PASSWORD}
    )

    # nem a senha certa passa enquanto a janela estiver estourada
    assert response.status_code == 429
    assert response.json()["detail"].startswith("muitas tentativas")
    assert 1 <= int(response.headers["retry-after"]) <= 60


def test_window_expiry_releases_the_limit(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    make_user()
    for _ in range(11):
        login(client)
    assert login(client) == 429

    db.execute(update(RateLimitBucket).values(window_start=func.now() - timedelta(seconds=61)))
    db.commit()

    assert login(client, DEFAULT_PASSWORD) == 200


def test_forwarded_header_ignored_without_trusted_proxy(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    make_user()
    statuses = [login(client, **{"X-Forwarded-For": f"10.0.0.{i}"}) for i in range(11)]

    assert statuses[-1] == 429


def test_login_is_limited_per_account_across_ips(
    client: TestClient, make_user: Callable[..., User], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "trust_proxy_headers", True)
    make_user()

    statuses = [login(client, **{"X-Forwarded-For": f"10.0.{i}.1, 172.16.0.1"}) for i in range(31)]

    assert statuses[:30] == [401] * 30
    assert statuses[30] == 429


def test_trusted_proxy_separates_ips(
    client: TestClient, make_user: Callable[..., User], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "trust_proxy_headers", True)
    make_user()
    for _ in range(10):
        login(client, **{"X-Forwarded-For": "10.0.0.1"})

    assert login(client, **{"X-Forwarded-For": "10.0.0.1"}) == 429
    assert login(client, **{"X-Forwarded-For": "10.0.0.2"}) == 401


def test_register_is_limited_per_ip(client: TestClient) -> None:
    statuses = [
        client.post(
            "/auth/register",
            json={"email": f"u{i}@example.com", "full_name": "Fulano", "password": "segredo123"},
        ).status_code
        for i in range(6)
    ]

    assert statuses == [201] * 5 + [429]


def test_import_is_limited_per_user(
    client: TestClient,
    auth_headers: dict[str, str],
    account_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limits, "IMPORT_PER_USER", rate_limits.Limit("import:user", 2, 3600))

    def upload() -> int:
        return client.post(
            "/imports",
            files={"file": ("x.ofx", (FIXTURES / "extrato.ofx").read_bytes())},
            data={"account_id": str(account_id)},
            headers=auth_headers,
        ).status_code

    assert [upload(), upload(), upload()] == [201, 201, 429]


def test_rate_limit_can_be_disabled(
    client: TestClient, make_user: Callable[..., User], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", False)
    make_user()

    assert {login(client) for _ in range(15)} == {401}


def test_prune_expired_removes_only_old_buckets(db: Session) -> None:
    limit = rate_limits.Limit("teste", 100, 60)
    rate_limits.hit(db, limit, "antigo")
    rate_limits.hit(db, limit, "novo")
    db.execute(
        update(RateLimitBucket)
        .where(RateLimitBucket.key == "teste:antigo")
        .values(window_start=func.now() - timedelta(days=2))
    )

    assert rate_limits.prune_expired(db) == 1
    assert [b.key for b in db.query(RateLimitBucket).all()] == ["teste:novo"]


def test_hit_occasionally_prunes(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(rate_limits, "prune_expired", lambda _db: calls.append(True) or 0)
    monkeypatch.setattr(rate_limits.random, "random", lambda: 0.0)

    rate_limits.hit(db, rate_limits.Limit("teste", 5, 60), "x")

    assert calls == [True]


def test_hit_survives_rollback_of_failed_request(db: Session) -> None:
    """Na API, um login com senha errada termina com rollback da sessão. A tentativa
    precisa ter sido gravada antes disso, senão o limite nunca seria atingido."""
    limit = rate_limits.Limit("teste", 5, 60)

    rate_limits.hit(db, limit, "x")
    db.rollback()

    bucket = db.get(RateLimitBucket, "teste:x")
    assert bucket is not None
    assert bucket.hits == 1
