"""Relatórios conferidos contra valores calculados à mão a partir do conjunto abaixo."""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_today
from app.main import app

TODAY = dt.date(2026, 11, 25)

# (conta, data, descrição, valor, categoria)
DATASET = [
    ("A", "2026-09-10", "Salário", "5000.00", "Salário"),
    ("A", "2026-10-05", "Salário", "5000.00", "Salário"),
    ("A", "2026-10-12", "Mercado", "-300.00", "Mercado"),
    ("A", "2026-10-20", "Restaurante", "-120.50", "Alimentação"),
    ("A", "2026-11-05", "Salário", "5200.00", "Salário"),
    ("A", "2026-11-06", "Aluguel", "-1500.00", "Moradia"),
    ("A", "2026-11-10", "Mercado", "-450.25", "Mercado"),
    ("A", "2026-11-15", "iFood", "-80.75", "Alimentação"),
    ("A", "2026-11-18", "Compra X", "-69.00", None),
    ("A", "2026-11-20", "Rendimento", "12.34", "Rendimentos"),
    ("B", "2026-11-21", "Mercado B", "-100.00", "Mercado"),
]
NOVEMBER = {"start_date": "2026-11-01", "end_date": "2026-11-30"}


@pytest.fixture(autouse=True)
def fixed_today() -> Iterator[None]:
    app.dependency_overrides[get_today] = lambda: TODAY
    yield
    app.dependency_overrides.pop(get_today, None)


@pytest.fixture
def dataset(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> dict[str, int]:
    accounts = {
        name: client.post("/accounts", json={"name": name}, headers=auth_headers).json()["id"]
        for name in ("A", "B")
    }
    for account, date, description, amount, category in DATASET:
        response = client.post(
            "/transactions",
            json={
                "account_id": accounts[account],
                "date": date,
                "description": description,
                "amount": amount,
                "category_id": category_ids[category] if category else None,
            },
            headers=auth_headers,
        )
        assert response.status_code == 201
    return accounts


def get(client: TestClient, headers: dict[str, str], path: str, **params: Any) -> Any:
    response = client.get(f"/reports/{path}", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


# ---------- resumo ----------


@pytest.mark.usefixtures("dataset")
def test_summary_november(client: TestClient, auth_headers: dict[str, str]) -> None:
    report = get(client, auth_headers, "summary", **NOVEMBER)

    assert report == {
        "period": NOVEMBER,
        "income": "5212.34",
        "expenses": "2200.00",
        "net": "3012.34",
        "savings_rate": 57.8,
        "transaction_count": 7,
        "average_daily_expense": "73.33",
    }


def test_summary_filtered_by_account(
    client: TestClient, auth_headers: dict[str, str], dataset: dict[str, int]
) -> None:
    report = get(client, auth_headers, "summary", account_id=dataset["B"], **NOVEMBER)

    assert (report["income"], report["expenses"], report["savings_rate"]) == (
        "0.00",
        "100.00",
        None,
    )


@pytest.mark.usefixtures("dataset")
def test_summary_defaults_to_current_month(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    report = get(client, auth_headers, "summary")

    assert report["period"] == {"start_date": "2026-11-01", "end_date": "2026-11-25"}
    assert report["transaction_count"] == 7


def test_summary_with_no_data(client: TestClient, auth_headers: dict[str, str]) -> None:
    report = get(client, auth_headers, "summary", **NOVEMBER)

    assert (report["income"], report["expenses"], report["net"]) == ("0.00", "0.00", "0.00")
    assert report["savings_rate"] is None
    assert report["transaction_count"] == 0


# ---------- por categoria ----------


@pytest.mark.usefixtures("dataset")
def test_expenses_by_category(client: TestClient, auth_headers: dict[str, str]) -> None:
    report = get(client, auth_headers, "by-category", **NOVEMBER)

    assert report["total"] == "2200.00"
    assert [
        (c["category_name"], c["total"], c["count"], c["percentage"]) for c in report["categories"]
    ] == [
        ("Moradia", "1500.00", 1, 68.2),
        ("Mercado", "550.25", 2, 25.0),
        ("Alimentação", "80.75", 1, 3.7),
        ("Sem categoria", "69.00", 1, 3.1),
    ]
    assert report["categories"][-1]["category_id"] is None


@pytest.mark.usefixtures("dataset")
def test_income_by_category(client: TestClient, auth_headers: dict[str, str]) -> None:
    report = get(client, auth_headers, "by-category", kind="income", **NOVEMBER)

    assert [(c["category_name"], c["total"]) for c in report["categories"]] == [
        ("Salário", "5200.00"),
        ("Rendimentos", "12.34"),
    ]


def test_by_category_with_no_data(client: TestClient, auth_headers: dict[str, str]) -> None:
    report = get(client, auth_headers, "by-category", **NOVEMBER)

    assert report["total"] == "0.00"
    assert report["categories"] == []


# ---------- mensal ----------


@pytest.mark.usefixtures("dataset")
def test_monthly_fills_empty_months(client: TestClient, auth_headers: dict[str, str]) -> None:
    report = get(client, auth_headers, "monthly", start_date="2026-08-01", end_date="2026-11-30")

    assert report["months"] == [
        {"month": "2026-08", "income": "0.00", "expenses": "0.00", "net": "0.00"},
        {"month": "2026-09", "income": "5000.00", "expenses": "0.00", "net": "5000.00"},
        {"month": "2026-10", "income": "5000.00", "expenses": "420.50", "net": "4579.50"},
        {"month": "2026-11", "income": "5212.34", "expenses": "2200.00", "net": "3012.34"},
    ]


@pytest.mark.usefixtures("dataset")
def test_monthly_defaults_to_last_12_months(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    report = get(client, auth_headers, "monthly")

    assert report["period"] == {"start_date": "2025-12-01", "end_date": "2026-11-25"}
    assert len(report["months"]) == 12
    assert report["months"][0]["month"] == "2025-12"
    assert report["months"][-1]["month"] == "2026-11"


@pytest.mark.parametrize(
    ("today", "expected_start"),
    [(dt.date(2026, 1, 31), "2025-02-01"), (dt.date(2026, 12, 1), "2026-01-01")],
)
def test_last_12_months_across_year_boundary(
    client: TestClient, auth_headers: dict[str, str], today: dt.date, expected_start: str
) -> None:
    app.dependency_overrides[get_today] = lambda: today

    report = get(client, auth_headers, "monthly")

    assert report["period"]["start_date"] == expected_start
    assert len(report["months"]) == 12


def test_only_end_date_before_default_start(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    report = get(client, auth_headers, "summary", end_date="2026-10-15")

    assert report["period"] == {"start_date": "2026-10-01", "end_date": "2026-10-15"}


# ---------- maiores despesas ----------


@pytest.mark.usefixtures("dataset")
def test_top_expenses(client: TestClient, auth_headers: dict[str, str]) -> None:
    report = get(client, auth_headers, "top-expenses", limit=3, **NOVEMBER)

    assert [(i["description"], i["amount"], i["category_name"]) for i in report["items"]] == [
        ("Aluguel", "-1500.00", "Moradia"),
        ("Mercado", "-450.25", "Mercado"),
        ("Mercado B", "-100.00", "Mercado"),
    ]


@pytest.mark.usefixtures("dataset")
def test_top_expenses_uncategorized_has_null_category(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    report = get(client, auth_headers, "top-expenses", **NOVEMBER)

    compra = next(i for i in report["items"] if i["description"] == "Compra X")
    assert compra["category_name"] is None
    assert len(report["items"]) == 5


# ---------- validação e isolamento ----------


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("summary", {"start_date": "2026-12-01", "end_date": "2026-11-01"}),
        ("summary", {"start_date": "2000-01-01", "end_date": "2026-11-01"}),
        ("by-category", {"kind": "outro"}),
        ("top-expenses", {"limit": 0}),
        ("top-expenses", {"limit": 51}),
        ("monthly", {"parametro_invalido": 1}),
    ],
)
def test_invalid_params(
    client: TestClient, auth_headers: dict[str, str], path: str, params: dict[str, Any]
) -> None:
    response = client.get(f"/reports/{path}", params=params, headers=auth_headers)

    assert response.status_code == 422


@pytest.mark.usefixtures("dataset")
def test_reports_only_include_own_transactions(
    client: TestClient, other_headers: dict[str, str]
) -> None:
    assert get(client, other_headers, "summary", **NOVEMBER)["transaction_count"] == 0
    assert get(client, other_headers, "by-category", **NOVEMBER)["categories"] == []
    assert get(client, other_headers, "top-expenses", **NOVEMBER)["items"] == []
    months = get(client, other_headers, "monthly", **NOVEMBER)["months"]
    assert months == [{"month": "2026-11", "income": "0.00", "expenses": "0.00", "net": "0.00"}]


def test_reports_require_auth(client: TestClient) -> None:
    for path in ("summary", "by-category", "monthly", "top-expenses"):
        assert client.get(f"/reports/{path}").status_code == 401


def test_get_today_returns_current_date() -> None:
    assert get_today() == dt.date.today()
