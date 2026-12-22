import datetime as dt
from collections.abc import Callable, Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_today
from app.main import app
from app.models import Account, Transaction, User
from app.models.enums import AccountType
from app.services.budgets import month_bounds
from tests.conftest import workspace_of

from .test_reports import TODAY, dataset  # noqa: F401  (reaproveita o conjunto de dados)


@pytest.fixture(autouse=True)
def fixed_today() -> Iterator[None]:
    app.dependency_overrides[get_today] = lambda: TODAY
    yield
    app.dependency_overrides.pop(get_today, None)


def create_budget(
    client: TestClient, headers: dict[str, str], category_id: int, limit: str
) -> dict[str, object]:
    response = client.post(
        "/budgets", json={"category_id": category_id, "monthly_limit": limit}, headers=headers
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


@pytest.mark.usefixtures("dataset")
def test_budget_status(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    for name, limit in [
        ("Mercado", "500"),
        ("Alimentação", "100"),
        ("Moradia", "2000"),
        ("Lazer", "50"),
    ]:
        create_budget(client, auth_headers, category_ids[name], limit)

    report = client.get("/budgets/status", params={"month": "2026-11"}, headers=auth_headers).json()

    assert report["month"] == "2026-11"
    assert report["total_limit"] == "2650.00"
    assert report["total_spent"] == "2131.00"
    assert [
        (b["category_name"], b["spent"], b["remaining"], b["percentage_used"], b["status"])
        for b in report["budgets"]
    ] == [
        ("Alimentação", "80.75", "19.25", 80.8, "warning"),
        ("Lazer", "0.00", "50.00", 0.0, "ok"),
        ("Mercado", "550.25", "-50.25", 110.1, "exceeded"),
        ("Moradia", "1500.00", "500.00", 75.0, "ok"),
    ]


@pytest.mark.usefixtures("dataset")
def test_budget_status_other_month_and_default(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    create_budget(client, auth_headers, category_ids["Mercado"], "500")

    october = client.get(
        "/budgets/status", params={"month": "2026-10"}, headers=auth_headers
    ).json()
    default = client.get("/budgets/status", headers=auth_headers).json()

    assert october["budgets"][0]["spent"] == "300.00"
    assert october["budgets"][0]["percentage_used"] == 60.0
    assert default["month"] == "2026-11"


@pytest.mark.usefixtures("dataset")
def test_exactly_100_percent_is_warning_not_exceeded(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    create_budget(client, auth_headers, category_ids["Moradia"], "1500")

    report = client.get("/budgets/status", params={"month": "2026-11"}, headers=auth_headers)

    assert report.json()["budgets"][0]["status"] == "warning"


def test_budget_crud(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    budget = create_budget(client, auth_headers, category_ids["Lazer"], "300.00")
    assert budget["monthly_limit"] == "300.00"

    updated = client.patch(
        f"/budgets/{budget['id']}", json={"monthly_limit": "350.50"}, headers=auth_headers
    )
    assert updated.json()["monthly_limit"] == "350.50"
    assert [b["id"] for b in client.get("/budgets", headers=auth_headers).json()] == [budget["id"]]

    assert client.delete(f"/budgets/{budget['id']}", headers=auth_headers).status_code == 204
    assert client.get("/budgets", headers=auth_headers).json() == []


def test_budget_validation(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    category_ids: dict[str, int],
) -> None:
    create_budget(client, auth_headers, category_ids["Lazer"], "100")
    other_category = client.get("/categories", headers=other_headers).json()[0]["id"]

    def post(category_id: int, limit: str) -> int:
        return client.post(
            "/budgets",
            json={"category_id": category_id, "monthly_limit": limit},
            headers=auth_headers,
        ).status_code

    assert post(category_ids["Lazer"], "200") == 409
    assert post(category_ids["Salário"], "100") == 422
    assert post(other_category, "100") == 422
    assert post(category_ids["Viagem"], "0") == 422
    assert post(category_ids["Viagem"], "-10") == 422


@pytest.mark.parametrize("month", ["2026-13", "2026-1", "26-11", "novembro"])
def test_invalid_month(client: TestClient, auth_headers: dict[str, str], month: str) -> None:
    response = client.get("/budgets/status", params={"month": month}, headers=auth_headers)

    assert response.status_code == 422


def test_budgets_are_isolated(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    category_ids: dict[str, int],
) -> None:
    budget = create_budget(client, auth_headers, category_ids["Lazer"], "100")

    assert client.get("/budgets", headers=other_headers).json() == []
    assert client.get("/budgets/status", headers=other_headers).json()["budgets"] == []
    assert (
        client.patch(
            f"/budgets/{budget['id']}", json={"monthly_limit": "1"}, headers=other_headers
        ).status_code
        == 404
    )
    assert client.delete(f"/budgets/{budget['id']}", headers=other_headers).status_code == 404


def test_budget_spent_ignores_other_users_transactions(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    category_ids: dict[str, int],
) -> None:
    create_budget(client, auth_headers, category_ids["Lazer"], "100")
    other_account = client.post("/accounts", json={"name": "B"}, headers=other_headers).json()
    client.post(
        "/transactions",
        json={
            "account_id": other_account["id"],
            "category_id": category_ids["Lazer"],  # categoria alheia: a API recusa
            "date": "2026-11-10",
            "description": "x",
            "amount": "-90",
        },
        headers=other_headers,
    )

    report = client.get("/budgets/status", params={"month": "2026-11"}, headers=auth_headers)

    assert report.json()["budgets"][0]["spent"] == "0.00"


@pytest.mark.parametrize(
    ("month", "expected"),
    [
        ("2026-02", (dt.date(2026, 2, 1), dt.date(2026, 2, 28))),
        ("2028-02", (dt.date(2028, 2, 1), dt.date(2028, 2, 29))),
        ("2026-12", (dt.date(2026, 12, 1), dt.date(2026, 12, 31))),
    ],
)
def test_month_bounds(month: str, expected: tuple[dt.date, dt.date]) -> None:
    assert month_bounds(month) == expected


def test_refunds_do_not_reduce_or_add_to_spent(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    """Só valores negativos contam como gasto; um estorno (positivo) é ignorado."""
    create_budget(client, auth_headers, category_ids["Compras"], "500")
    for amount in ["-200.00", "80.00"]:
        client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "category_id": category_ids["Compras"],
                "date": "2026-11-10",
                "description": "Loja",
                "amount": amount,
            },
            headers=auth_headers,
        )

    report = client.get("/budgets/status", params={"month": "2026-11"}, headers=auth_headers)

    assert report.json()["budgets"][0]["spent"] == "200.00"


def test_budget_ignores_foreign_rows_even_if_inserted_directly(
    client: TestClient,
    db: Session,
    auth_headers: dict[str, str],
    make_user: Callable[..., User],
    category_ids: dict[str, int],
) -> None:
    """Defesa em profundidade: mesmo uma linha inconsistente de outro usuário com a minha
    categoria (impossível pela API) não entra no meu gasto."""
    create_budget(client, auth_headers, category_ids["Lazer"], "100")
    intruder = make_user(email="intruso@example.com")
    intruder_ws = workspace_of(db, intruder)
    account = Account(workspace_id=intruder_ws, name="X", type=AccountType.CHECKING)
    db.add(account)
    db.flush()
    db.add(
        Transaction(
            workspace_id=intruder_ws,
            account_id=account.id,
            category_id=category_ids["Lazer"],
            date=dt.date(2026, 11, 10),
            description="x",
            amount=Decimal("-90"),
        )
    )
    db.commit()

    report = client.get("/budgets/status", params={"month": "2026-11"}, headers=auth_headers)

    assert report.json()["budgets"][0]["spent"] == "0.00"
