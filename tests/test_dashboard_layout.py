"""Layout do Painel por pessoa: padrão, salvar, validar, restaurar e a conta demo."""

from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User
from app.schemas.dashboard import DEFAULT_CARDS, DEFAULT_METRICS

URL = "/users/me/dashboard"


def h(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


def test_default_layout_for_new_user(client: TestClient, auth_headers: dict[str, str]) -> None:
    body = client.get(URL, headers=auth_headers).json()
    assert body == {"cards": DEFAULT_CARDS, "metrics": DEFAULT_METRICS, "customized": False}


def test_save_and_read_back(
    client: TestClient, auth_headers: dict[str, str], other_headers: dict[str, str]
) -> None:
    layout = {"cards": ["bills", "categories"], "metrics": ["forecast", "net"]}
    saved = client.put(URL, json=layout, headers=auth_headers)
    assert saved.status_code == 200
    assert saved.json() == {**layout, "customized": True}
    assert client.get(URL, headers=auth_headers).json() == {**layout, "customized": True}
    # cada pessoa tem o seu
    assert client.get(URL, headers=other_headers).json()["customized"] is False


def test_all_cards_can_be_hidden(client: TestClient, auth_headers: dict[str, str]) -> None:
    body = client.put(URL, json={"cards": [], "metrics": ["net"]}, headers=auth_headers).json()
    assert body["cards"] == []


def test_rejects_unknown_repeated_or_too_many(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    bad = [
        {"cards": ["nada"], "metrics": ["net"]},
        {"cards": ["bills", "bills"], "metrics": ["net"]},
        {"cards": [], "metrics": []},
        {"cards": [], "metrics": ["net", "net"]},
        {
            "cards": [],
            "metrics": [
                "income",
                "expenses",
                "net",
                "savings_rate",
                "forecast",
                "receivable",
                "extra_income",
            ],
        },
    ]
    for layout in bad:
        assert client.put(URL, json=layout, headers=auth_headers).status_code == 422, layout
    assert client.get(URL, headers=auth_headers).json()["customized"] is False


def test_reset_goes_back_to_default(client: TestClient, auth_headers: dict[str, str]) -> None:
    client.put(URL, json={"cards": ["balance"], "metrics": ["net"]}, headers=auth_headers)
    reset = client.delete(URL, headers=auth_headers)
    assert reset.status_code == 200
    assert reset.json()["customized"] is False
    assert client.get(URL, headers=auth_headers).json()["cards"] == DEFAULT_CARDS


def test_stale_saved_items_are_dropped(
    client: TestClient, db: Session, make_user: Callable[..., User]
) -> None:
    """Um quadro que saiu do app (ou um JSON estranho) não quebra o Painel de ninguém."""
    user = make_user()
    user.dashboard_layout = {"cards": ["velho", "bills", "bills"], "metrics": ["sumiu"]}
    db.commit()
    body = client.get(URL, headers=h(user)).json()
    assert body == {"cards": ["bills"], "metrics": DEFAULT_METRICS, "customized": True}
    user.dashboard_layout = {"cards": "não é lista"}
    db.commit()
    assert client.get(URL, headers=h(user)).json()["cards"] == []


def test_demo_reads_default_but_cannot_change(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    demo = make_user(email=get_settings().demo_email, full_name="Demo")
    assert client.get(URL, headers=h(demo)).json()["customized"] is False
    layout = {"cards": ["bills"], "metrics": ["net"]}
    assert client.put(URL, json=layout, headers=h(demo)).status_code == 403
    assert client.delete(URL, headers=h(demo)).status_code == 403


def test_requires_login(client: TestClient) -> None:
    assert client.get(URL).status_code == 401
