import datetime as dt

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.scripts.seed import DEMO_EMAIL, generate, seed
from app.services import users

TODAY = dt.date(2026, 11, 25)


def test_generate_is_deterministic_and_stops_at_today() -> None:
    first = generate(TODAY)
    second = generate(TODAY)

    assert first == second
    lines = first[0].decode().splitlines()[1:] + first[1].decode().splitlines()[1:]
    dates = [dt.datetime.strptime(line.split(",")[0], "%d/%m/%Y").date() for line in lines]
    assert max(dates) <= TODAY
    assert min(dates) >= dt.date(2026, 6, 1)


def test_seed_creates_categorized_demo_data(db: Session, client: TestClient) -> None:
    message = seed(db, TODAY)

    assert DEMO_EMAIL in message
    user = users.get_by_email(db, DEMO_EMAIL)
    assert user is not None
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}

    accounts = client.get("/accounts", headers=headers).json()
    assert {a["name"] for a in accounts} == {"Conta Nubank", "Cartão Nubank"}
    txs = client.get("/transactions", params={"limit": 200}, headers=headers).json()
    assert txs["total"] > 150
    categorized = [t for t in txs["items"] if t["category_id"] is not None]
    assert len(categorized) / len(txs["items"]) > 0.9
    assert len(client.get("/budgets", headers=headers).json()) == 5


def test_seed_is_idempotent_and_supports_reset(db: Session) -> None:
    seed(db, TODAY)
    first_id = users.get_by_email(db, DEMO_EMAIL).id  # type: ignore[union-attr]

    assert "já existe" in seed(db, TODAY)
    assert "criado" in seed(db, TODAY, reset=True)
    assert users.get_by_email(db, DEMO_EMAIL).id != first_id  # type: ignore[union-attr]


def test_seed_creates_planning_for_current_month(db: Session, client: TestClient) -> None:
    seed(db, TODAY)
    user = users.get_by_email(db, DEMO_EMAIL)
    assert user is not None
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}

    plan = client.get("/planning/summary", params={"month": "2026-11"}, headers=headers).json()
    assert plan["salary"] == "7200.00"
    assert plan["total_income"] == "8100.00"  # salário fixo + freela
    assert plan["receivables_total"] == "750.00"
    assert [p["person"] for p in plan["receivables_by_person"]] == ["Carla", "Bruno"]
    assert plan["available_months"][-1] == "2027-07"  # 12ª parcela do notebook
    future = client.get("/planning/summary", params={"month": "2027-05"}, headers=headers).json()
    assert future["salary"] == "7200.00"  # o salário fixo segue nos meses seguintes
    salary = client.get("/planning/salary", headers=headers).json()
    assert salary["history"][0]["effective_from"] == "2026-06"
