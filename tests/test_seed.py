import datetime as dt
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.scripts.seed import DEMO_EMAIL, DEMO_PASSWORD, PARTNER_EMAIL, generate, seed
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
    # as faturas pagas pela corrente ficam marcadas como transferência, sem sobrar par
    marked = [t for t in txs["items"] if t["is_transfer"]]
    assert len(marked) == 10  # 5 faturas (jul a nov), cada uma com as duas pontas
    assert {t["description"] for t in marked} == {
        "Pagamento de fatura - CARTAO NUBANK",
        "Pagamento recebido",
    }
    suggested = client.get("/transactions/transfers/suggestions", headers=headers).json()
    assert suggested == []


def test_seed_is_idempotent_and_supports_reset(db: Session) -> None:
    seed(db, TODAY)
    first_id = users.get_by_email(db, DEMO_EMAIL).id  # type: ignore[union-attr]

    first_partner = users.get_by_email(db, PARTNER_EMAIL).id  # type: ignore[union-attr]

    assert "já existe" in seed(db, TODAY)
    assert "criado" in seed(db, TODAY, reset=True)
    assert users.get_by_email(db, DEMO_EMAIL).id != first_id  # type: ignore[union-attr]
    assert users.get_by_email(db, PARTNER_EMAIL).id != first_partner  # type: ignore[union-attr]


def test_seed_creates_planning_for_current_month(db: Session, client: TestClient) -> None:
    seed(db, TODAY)
    user = users.get_by_email(db, DEMO_EMAIL)
    assert user is not None
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}

    plan = client.get("/planning/summary", params={"month": "2026-11"}, headers=headers).json()
    assert plan["salary"] == "7200.00"
    assert plan["extra_income"] == "900.00"  # o freela
    # o depósito do salário no extrato não soma de novo; o rendimento da poupança, sim
    assert Decimal(plan["total_income"]) == 7200 + 900 + Decimal(plan["statement_income"])
    assert 0 < Decimal(plan["statement_income"]) < 100
    # as contas do mês que vieram no extrato estão ligadas a ele: nada sobra para ligar
    assert (
        client.get("/planning/matches", params={"month": "2026-11"}, headers=headers).json() == []
    )
    assert plan["receivables_total"] == "750.00"
    assert [p["person"] for p in plan["receivables_by_person"]] == ["Carla", "Bruno"]
    assert plan["available_months"][-1] == "2027-07"  # 12ª parcela do notebook
    future = client.get("/planning/summary", params={"month": "2027-05"}, headers=headers).json()
    assert future["salary"] == "7200.00"  # o salário fixo segue nos meses seguintes
    salary = client.get("/planning/salary", headers=headers).json()
    assert salary["history"][0]["effective_from"] == "2026-06"


def test_seed_shares_a_workspace_with_a_fictional_partner(db: Session, client: TestClient) -> None:
    seed(db, TODAY)
    demo = users.get_by_email(db, DEMO_EMAIL)
    assert demo is not None
    headers = {"Authorization": f"Bearer {create_access_token(str(demo.id))}"}

    pessoal, casa = client.get("/workspaces", headers=headers).json()
    assert (pessoal["name"], pessoal["role"], pessoal["is_default"]) == ("Pessoal", "owner", True)
    assert (casa["name"], casa["role"]) == ("Casa", "editor")
    members = client.get(f"/workspaces/{casa['id']}/members", headers=headers).json()
    assert {(m["full_name"], m["role"]) for m in members} == {
        ("Rafael Demo", "owner"),
        ("Usuária Demo", "editor"),
    }

    in_casa = {**headers, "X-Workspace-Id": str(casa["id"])}
    plan = client.get("/planning/summary", params={"month": "2026-11"}, headers=in_casa).json()
    assert [(m["full_name"], m["amount"]) for m in plan["salary_by_member"]] == [
        ("Usuária Demo", "7200.00"),
        ("Rafael Demo", "6800.00"),
    ]
    assert plan["total_income"] == "14000.00"
    assert {e["created_by_name"] for e in plan["expenses"]} == {"Usuária Demo", "Rafael Demo"}
    shared = client.get("/transactions", params={"limit": 200}, headers=in_casa).json()["items"]
    assert {t["created_by_name"] for t in shared} == {"Usuária Demo", "Rafael Demo"}
    assert max(t["date"] for t in shared) <= TODAY.isoformat()
    assert len(client.get("/budgets", headers=in_casa).json()) == 2
    # o workspace pessoal continua só da demo
    own = client.get("/transactions", params={"limit": 200}, headers=headers).json()["items"]
    assert {t["created_by_name"] for t in own} == {"Usuária Demo"}


def test_nobody_logs_in_as_the_partner(db: Session) -> None:
    seed(db, TODAY)
    partner = users.get_by_email(db, PARTNER_EMAIL)

    assert partner is not None
    assert partner.google_sub is None
    assert users.authenticate(db, PARTNER_EMAIL, DEMO_PASSWORD) is None
