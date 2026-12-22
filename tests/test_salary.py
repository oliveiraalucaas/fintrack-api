"""Salário fixo: um valor salvo vale no mês dele e nos seguintes, até o próximo valor."""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_today
from app.main import app
from app.models.salary import SalarySetting
from tests.conftest import workspace_of

TODAY = dt.date(2026, 12, 15)


@pytest.fixture(autouse=True)
def fixed_today() -> Iterator[None]:
    app.dependency_overrides[get_today] = lambda: TODAY
    yield
    app.dependency_overrides.pop(get_today, None)


def set_salary(client: TestClient, headers: dict[str, str], **payload: Any) -> Any:
    response = client.put("/planning/salary", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def salary_in(client: TestClient, headers: dict[str, str], month: str) -> str:
    response = client.get("/planning/summary", params={"month": month}, headers=headers)
    return str(response.json()["salary"])


def test_no_salary_by_default(client: TestClient, auth_headers: dict[str, str]) -> None:
    status = client.get("/planning/salary", headers=auth_headers).json()

    assert status == {"month": "2026-12", "current": None, "history": []}
    assert salary_in(client, auth_headers, "2026-12") == "0.00"


def test_salary_carries_over_to_following_months(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    body = set_salary(client, auth_headers, amount="7200.00", pay_day=5)

    assert body["current"] == {"amount": "7200.00", "pay_day": 5, "effective_from": "2026-12"}
    assert salary_in(client, auth_headers, "2026-11") == "0.00"  # mês anterior não muda
    for month in ["2026-12", "2027-01", "2027-06", "2030-12"]:
        assert salary_in(client, auth_headers, month) == "7200.00"


def test_raise_keeps_previous_months(client: TestClient, auth_headers: dict[str, str]) -> None:
    set_salary(client, auth_headers, amount="7200", effective_from="2026-12")
    set_salary(client, auth_headers, amount="8000", effective_from="2027-03")

    assert salary_in(client, auth_headers, "2027-02") == "7200.00"
    assert salary_in(client, auth_headers, "2027-03") == "8000.00"
    assert salary_in(client, auth_headers, "2027-12") == "8000.00"
    history = client.get("/planning/salary", headers=auth_headers).json()["history"]
    assert [(h["effective_from"], h["amount"]) for h in history] == [
        ("2026-12", "7200.00"),
        ("2027-03", "8000.00"),
    ]


def test_editing_an_earlier_month_stops_at_the_next_change(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    set_salary(client, auth_headers, amount="7200", effective_from="2026-12")
    set_salary(client, auth_headers, amount="8000", effective_from="2027-03")
    set_salary(client, auth_headers, amount="7500", effective_from="2027-01")

    assert salary_in(client, auth_headers, "2026-12") == "7200.00"
    assert salary_in(client, auth_headers, "2027-02") == "7500.00"
    assert salary_in(client, auth_headers, "2027-03") == "8000.00"


def test_saving_same_month_again_replaces(client: TestClient, auth_headers: dict[str, str]) -> None:
    set_salary(client, auth_headers, amount="7200", pay_day=5)
    body = set_salary(client, auth_headers, amount="7350.50", pay_day=10)

    assert body["current"] == {"amount": "7350.50", "pay_day": 10, "effective_from": "2026-12"}
    assert len(body["history"]) == 1


def test_zero_ends_the_salary(client: TestClient, auth_headers: dict[str, str]) -> None:
    set_salary(client, auth_headers, amount="7200", effective_from="2026-12")
    set_salary(client, auth_headers, amount="0", effective_from="2027-04")

    assert salary_in(client, auth_headers, "2027-03") == "7200.00"
    assert salary_in(client, auth_headers, "2027-04") == "0.00"
    status = client.get("/planning/salary", params={"month": "2027-05"}, headers=auth_headers)
    assert status.json()["current"] is None


def test_salary_enters_summary_formulas(client: TestClient, auth_headers: dict[str, str]) -> None:
    """Salário 7000 + freela 1000; despesa prevista 3000 (real 2800); a receber 500.

    entradas 8000 | renda total 8500 | despesas 2800 | saldo 5200 | sobra 5500 | 35,3%
    """
    set_salary(client, auth_headers, amount="7000")
    for payload in [
        {"kind": "income", "description": "Freela", "expected_amount": "1000"},
        {
            "kind": "expense",
            "description": "Contas",
            "expected_amount": "3000",
            "actual_amount": "2800",
        },
        {
            "kind": "receivable",
            "description": "Empréstimo",
            "person": "Bruno",
            "expected_amount": "500",
        },
    ]:
        response = client.post(
            "/planning/entries", json={"due_date": "2026-12-10", **payload}, headers=auth_headers
        )
        assert response.status_code == 201

    data = client.get("/planning/summary", headers=auth_headers).json()

    assert data["salary"] == "7000.00"
    assert data["total_income"] == "8000.00"
    assert data["total_with_receivables"] == "8500.00"
    assert data["current_balance"] == "5200.00"
    assert data["forecast_surplus"] == "5500.00"
    assert data["committed_percentage"] == 35.3


def test_balance_evolution_includes_salary_of_each_month(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    set_salary(client, auth_headers, amount="5000", effective_from="2026-12")
    set_salary(client, auth_headers, amount="6000", effective_from="2027-02")
    for month in ["2026-11", "2026-12", "2027-01", "2027-02"]:
        client.post(
            "/planning/entries",
            json={
                "kind": "expense",
                "description": "Parcela",
                "due_date": f"{month}-10",
                "expected_amount": "1000",
            },
            headers=auth_headers,
        )

    data = client.get("/planning/summary", headers=auth_headers).json()

    assert data["balance_evolution"] == [
        {"month": "2026-11", "balance": "-1000.00"},  # antes do salário começar
        {"month": "2026-12", "balance": "4000.00"},
        {"month": "2027-01", "balance": "4000.00"},
        {"month": "2027-02", "balance": "5000.00"},
    ]


def test_salary_is_per_user(
    client: TestClient, auth_headers: dict[str, str], other_headers: dict[str, str]
) -> None:
    set_salary(client, auth_headers, amount="7200")

    assert salary_in(client, other_headers, "2026-12") == "0.00"
    assert client.get("/planning/salary", headers=other_headers).json()["history"] == []


@pytest.mark.parametrize(
    "payload",
    [
        {"amount": "-1"},
        {"amount": "100", "pay_day": 0},
        {"amount": "100", "pay_day": 32},
        {"amount": "100", "effective_from": "2026-13"},
        {"amount": "100", "effective_from": "2026-12-01"},
        {},
    ],
)
def test_invalid_salary_is_rejected(
    client: TestClient, auth_headers: dict[str, str], payload: dict[str, Any]
) -> None:
    response = client.put("/planning/salary", json=payload, headers=auth_headers)

    assert response.status_code == 422


def test_salary_requires_authentication(client: TestClient) -> None:
    assert client.put("/planning/salary", json={"amount": "1"}).status_code == 401


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"amount": -1}, "ck_salary_settings_amount_not_negative"),
        ({"pay_day": 32}, "ck_salary_settings_pay_day_range"),
        ({"effective_from": dt.date(2026, 12, 2)}, "ck_salary_settings_effective_from_first_day"),
    ],
)
def test_database_constraints(
    db: Session, make_user: Any, fields: dict[str, Any], constraint: str
) -> None:
    user = make_user()
    values: dict[str, Any] = {
        "workspace_id": workspace_of(db, user),
        "user_id": user.id,
        "effective_from": dt.date(2026, 12, 1),
        "amount": 100,
        "pay_day": 5,
        **fields,
    }
    db.add(SalarySetting(**values))

    with pytest.raises(IntegrityError, match=constraint):
        db.flush()


def test_one_value_per_month_in_database(db: Session, make_user: Any) -> None:
    user = make_user()
    for amount in (100, 200):
        db.add(
            SalarySetting(
                workspace_id=workspace_of(db, user),
                user_id=user.id,
                effective_from=dt.date(2026, 12, 1),
                amount=amount,
                pay_day=5,
            )
        )

    with pytest.raises(IntegrityError, match="uq_salary_settings_member_month"):
        db.flush()
