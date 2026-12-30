"""Planejamento mensal: a lógica do Dashboard Financeiro da planilha (Apps Script) na API.

Os valores esperados do resumo foram calculados à mão, com as mesmas fórmulas do
getDashboardData original.
"""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_today
from app.main import app
from app.models.enums import PlannedKind
from app.models.planned_entry import PlannedEntry
from app.services.planning import add_months
from tests.conftest import workspace_of

TODAY = dt.date(2026, 12, 15)


@pytest.fixture(autouse=True)
def fixed_today() -> Iterator[None]:
    app.dependency_overrides[get_today] = lambda: TODAY
    yield
    app.dependency_overrides.pop(get_today, None)


def create(client: TestClient, headers: dict[str, str], **payload: Any) -> Any:
    body = {"kind": "expense", "due_date": "2026-12-10", "description": "Conta", **payload}
    response = client.post("/planning/entries", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def summary(client: TestClient, headers: dict[str, str], month: str | None = None) -> Any:
    params = {"month": month} if month else {}
    response = client.get("/planning/summary", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


# ---------- datas das parcelas ----------


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (dt.date(2026, 1, 10), 1, dt.date(2026, 2, 10)),
        (dt.date(2026, 1, 31), 1, dt.date(2026, 2, 28)),  # setMonth daria 03/03
        (dt.date(2028, 1, 31), 1, dt.date(2028, 2, 29)),  # ano bissexto
        (dt.date(2026, 3, 31), 1, dt.date(2026, 4, 30)),
        (dt.date(2026, 11, 15), 2, dt.date(2027, 1, 15)),  # vira o ano
        (dt.date(2026, 12, 31), 14, dt.date(2028, 2, 29)),
        (dt.date(2026, 5, 20), 0, dt.date(2026, 5, 20)),
    ],
)
def test_add_months_keeps_installment_in_right_month(
    start: dt.date, months: int, expected: dt.date
) -> None:
    assert add_months(start, months) == expected


# ---------- criação com parcelas (addLancamento v5) ----------


def test_single_entry_has_no_series(client: TestClient, auth_headers: dict[str, str]) -> None:
    body = create(client, auth_headers, expected_amount="120.00")

    assert body["series_id"] is None
    [entry] = body["entries"]
    assert entry["installment_label"] is None
    assert entry["status"] == "pending"
    assert entry["expected_amount"] == "120.00"
    assert entry["actual_amount"] is None


def test_installments_from_current_to_last_one_per_month(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    body = create(
        client,
        auth_headers,
        description="Notebook",
        due_date="2026-11-30",
        expected_amount="250.00",
        actual_amount="260.00",
        status="paid",
        installment_current=3,
        installment_total=6,
    )

    entries = body["entries"]
    assert [e["installment_label"] for e in entries] == ["3/6", "4/6", "5/6", "6/6"]
    assert [e["due_date"] for e in entries] == [
        "2026-11-30",
        "2026-12-30",
        "2027-01-30",
        "2027-02-28",
    ]
    assert {e["series_id"] for e in entries} == {body["series_id"]}
    assert all(e["expected_amount"] == "250.00" for e in entries)
    # valor real e status só valem para a parcela atual
    assert [e["actual_amount"] for e in entries] == ["260.00", None, None, None]
    assert [e["status"] for e in entries] == ["paid", "pending", "pending", "pending"]


def test_expected_falls_back_to_actual(client: TestClient, auth_headers: dict[str, str]) -> None:
    body = create(client, auth_headers, actual_amount="99.90", installment_total=2)

    assert [e["expected_amount"] for e in body["entries"]] == ["99.90", "99.90"]
    assert [e["actual_amount"] for e in body["entries"]] == ["99.90", None]


def test_receivable_series(client: TestClient, auth_headers: dict[str, str]) -> None:
    body = create(
        client,
        auth_headers,
        kind="receivable",
        person="Marcos",
        description="Empréstimo",
        expected_amount="200.00",
        installment_total=4,
        expected_date="2026-12-20",
    )

    assert len(body["entries"]) == 4
    assert all(e["person"] == "Marcos" for e in body["entries"])
    assert all(e["expected_date"] == "2026-12-20" for e in body["entries"])


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"expected_amount": "10", "installment_current": 5, "installment_total": 4}, "parcela"),
        ({}, "valor previsto"),
        ({"kind": "receivable", "expected_amount": "10"}, "pessoa"),
        ({"expected_amount": "0"}, ""),
        ({"expected_amount": "-5"}, ""),
        ({"expected_amount": "10", "installment_total": 121}, ""),
        ({"expected_amount": "10", "description": "   "}, ""),
        ({"expected_amount": "10", "kind": "transfer"}, ""),
    ],
)
def test_invalid_entries_are_rejected(
    client: TestClient, auth_headers: dict[str, str], payload: dict[str, Any], message: str
) -> None:
    body = {"kind": "expense", "due_date": "2026-12-10", "description": "Conta", **payload}
    response = client.post("/planning/entries", json=body, headers=auth_headers)

    assert response.status_code == 422
    assert message in response.text


def test_category_must_be_yours_and_match_kind(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    ok = create(client, auth_headers, expected_amount="10", category_id=category_ids["Moradia"])
    assert ok["entries"][0]["category_id"] == category_ids["Moradia"]

    wrong_kind = client.post(
        "/planning/entries",
        json={
            "kind": "expense",
            "due_date": "2026-12-10",
            "description": "Conta",
            "expected_amount": "10",
            "category_id": category_ids["Salário"],
        },
        headers=auth_headers,
    )
    missing = client.post(
        "/planning/entries",
        json={
            "kind": "income",
            "due_date": "2026-12-10",
            "description": "Salário",
            "expected_amount": "10",
            "category_id": 999_999,
        },
        headers=auth_headers,
    )

    assert wrong_kind.status_code == 422
    assert missing.status_code == 422


# ---------- resumo do mês (getDashboardData) ----------


@pytest.fixture
def december(client: TestClient, auth_headers: dict[str, str]) -> None:
    """Cenário calculado à mão:

    entradas: 5000 (só previsto) + 1000 (previsto 800, real 1000)            = 6000
    despesas (real ou previsto): 1800 + 120 + 350                           = 2270
    despesas previstas:          1800 + 120 + 300                           = 2220
    a receber pendente: Marcos 200 + 100, Ana 150 (os 999 de Ana já pagos)   = 450
    renda total 6450 | saldo atual 3730 | previsão de sobra 4230 | 34,4%
    novembro: 4000 - 1000 = 3000
    """
    h = auth_headers
    create(client, h, kind="income", description="Salário", expected_amount="5000")
    create(
        client, h, kind="income", description="Freela", expected_amount="800", actual_amount="1000"
    )
    create(
        client,
        h,
        description="Aluguel",
        expected_amount="1800",
        actual_amount="1800",
        status="paid",
    )
    create(client, h, description="Internet", expected_amount="120")
    create(
        client,
        h,
        description="Cartão",
        expected_amount="300",
        actual_amount="350",
        status="paid",
    )
    for person, amount, status in [
        ("Marcos", "200", "pending"),
        ("Ana", "150", "pending"),
        ("Marcos", "100", "pending"),
        ("Ana", "999", "paid"),
    ]:
        create(
            client,
            h,
            kind="receivable",
            person=person,
            description="Empréstimo",
            expected_amount=amount,
            status=status,
        )
    create(client, h, kind="income", due_date="2026-11-05", expected_amount="4000")
    create(client, h, due_date="2026-11-10", expected_amount="1000")
    create(
        client,
        h,
        kind="receivable",
        person="Ana",
        due_date="2027-01-10",
        expected_amount="50",
    )


@pytest.mark.usefixtures("december")
def test_summary_matches_spreadsheet_formulas(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    data = summary(client, auth_headers, "2026-12")

    assert data["total_income"] == "6000.00"
    assert data["expenses_total"] == "2270.00"
    assert data["expenses_expected"] == "2220.00"
    assert data["expenses_pending"] == "120.00"
    assert data["receivables_total"] == "450.00"
    assert data["total_with_receivables"] == "6450.00"
    assert data["current_balance"] == "3730.00"
    assert data["forecast_surplus"] == "4230.00"
    assert data["committed_percentage"] == 34.4


@pytest.mark.usefixtures("december")
def test_summary_lists(client: TestClient, auth_headers: dict[str, str]) -> None:
    data = summary(client, auth_headers, "2026-12")

    # despesas da maior para a menor, pelo valor real (ou previsto)
    assert [e["description"] for e in data["expenses"]] == ["Aluguel", "Cartão", "Internet"]
    # a receber: só o que ainda está pendente
    assert sorted(r["expected_amount"] for r in data["receivables"]) == [
        "100.00",
        "150.00",
        "200.00",
    ]
    assert data["receivables_by_person"] == [
        {"person": "Marcos", "total": "300.00"},
        {"person": "Ana", "total": "150.00"},
    ]
    assert data["available_months"] == ["2026-11", "2026-12", "2027-01"]
    # evolução: só meses com entradas ou despesas
    assert data["balance_evolution"] == [
        {"month": "2026-11", "balance": "3000.00"},
        {"month": "2026-12", "balance": "3730.00"},
    ]


@pytest.mark.usefixtures("december")
def test_summary_defaults_to_current_month(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """A planilha abria no último mês com dados, que com parcelas pode ser daqui a um ano."""
    assert summary(client, auth_headers)["month"] == "2026-12"


def test_empty_month_is_all_zero(client: TestClient, auth_headers: dict[str, str]) -> None:
    data = summary(client, auth_headers, "2030-01")

    assert data["total_income"] == "0.00"
    assert data["forecast_surplus"] == "0.00"
    assert data["committed_percentage"] == 0.0
    assert data["expenses"] == []
    assert data["available_months"] == []


@pytest.mark.usefixtures("december")
def test_summary_is_isolated_per_user(client: TestClient, other_headers: dict[str, str]) -> None:
    data = summary(client, other_headers, "2026-12")

    assert data["total_income"] == "0.00"
    assert data["available_months"] == []


def test_invalid_month_is_rejected(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/planning/summary", params={"month": "2026-13"}, headers=auth_headers)

    assert response.status_code == 422


# ---------- listar, atualizar e apagar ----------


@pytest.mark.usefixtures("december")
def test_list_filters(client: TestClient, auth_headers: dict[str, str]) -> None:
    def ids(**params: str) -> list[str]:
        response = client.get("/planning/entries", params=params, headers=auth_headers)
        assert response.status_code == 200
        return [e["description"] for e in response.json()]

    assert len(ids(month="2026-12")) == 9
    assert ids(month="2026-12", kind="expense") == ["Aluguel", "Internet", "Cartão"]
    assert ids(month="2026-12", kind="expense", status="pending") == ["Internet"]
    assert len(ids(person="marcos")) == 2  # sem diferenciar maiúsculas


@pytest.mark.usefixtures("december")
def test_people(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/planning/people", headers=auth_headers)

    assert response.json() == ["Ana", "Marcos"]


def test_mark_as_paid_with_actual_amount(client: TestClient, auth_headers: dict[str, str]) -> None:
    entry = create(client, auth_headers, expected_amount="120")["entries"][0]

    response = client.patch(
        f"/planning/entries/{entry['id']}",
        json={"status": "paid", "actual_amount": "118.50"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "paid"
    assert response.json()["actual_amount"] == "118.50"
    data = summary(client, auth_headers, "2026-12")
    assert data["expenses_total"] == "118.50"
    assert data["expenses_pending"] == "0.00"


def test_back_to_pending_with_empty_actual_undoes_the_payment(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    entry = create(client, auth_headers, expected_amount="120", actual_amount="100")["entries"][0]
    client.patch(f"/planning/entries/{entry['id']}", json={"status": "paid"}, headers=auth_headers)

    response = client.patch(
        f"/planning/entries/{entry['id']}",
        json={"status": "pending", "actual_amount": None},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert (response.json()["status"], response.json()["actual_amount"]) == ("pending", None)


def test_null_does_not_erase_required_fields(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    entry = create(client, auth_headers, expected_amount="120", actual_amount="100")["entries"][0]

    response = client.patch(
        f"/planning/entries/{entry['id']}",
        json={"status": None, "actual_amount": None, "description": None, "notes": "ok"},
        headers=auth_headers,
    )

    body = response.json()
    assert body["status"] == "pending"
    assert body["actual_amount"] == "100.00"
    assert body["description"] == "Conta"
    assert body["notes"] == "ok"


def test_receivable_person_cannot_be_removed(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    entry = create(client, auth_headers, kind="receivable", person="Ana", expected_amount="50")[
        "entries"
    ][0]

    response = client.patch(
        f"/planning/entries/{entry['id']}", json={"person": None}, headers=auth_headers
    )

    assert response.status_code == 422


def test_update_checks_category(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    entry = create(client, auth_headers, expected_amount="10")["entries"][0]

    response = client.patch(
        f"/planning/entries/{entry['id']}",
        json={"category_id": category_ids["Salário"]},
        headers=auth_headers,
    )

    assert response.status_code == 422


def test_other_users_entries_are_404(
    client: TestClient, auth_headers: dict[str, str], other_headers: dict[str, str]
) -> None:
    entry = create(client, auth_headers, expected_amount="10")["entries"][0]
    url = f"/planning/entries/{entry['id']}"

    assert client.get(url, headers=other_headers).status_code == 404
    assert client.patch(url, json={"status": "paid"}, headers=other_headers).status_code == 404
    assert client.delete(url, headers=other_headers).status_code == 404
    assert client.get(url, headers=auth_headers).status_code == 200


def test_delete_one_installment_or_whole_series(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    entries = create(client, auth_headers, expected_amount="10", installment_total=3)["entries"]
    other = create(client, auth_headers, expected_amount="10", installment_total=2)["entries"]

    first = client.delete(f"/planning/entries/{entries[0]['id']}", headers=auth_headers)
    assert first.status_code == 204
    assert len(client.get("/planning/entries", headers=auth_headers).json()) == 4

    rest = client.delete(
        f"/planning/entries/{entries[1]['id']}",
        params={"whole_series": "true"},
        headers=auth_headers,
    )
    assert rest.status_code == 204
    remaining = client.get("/planning/entries", headers=auth_headers).json()
    assert [e["id"] for e in remaining] == [e["id"] for e in other]


def test_whole_series_on_single_entry_deletes_only_it(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    single = create(client, auth_headers, expected_amount="10")["entries"][0]
    create(client, auth_headers, expected_amount="10")

    client.delete(
        f"/planning/entries/{single['id']}",
        params={"whole_series": "true"},
        headers=auth_headers,
    )

    assert len(client.get("/planning/entries", headers=auth_headers).json()) == 1


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/planning/summary").status_code == 401


# ---------- regras no banco ----------


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"expected_amount": 0}, "ck_planned_entries_expected_amount_positive"),
        ({"actual_amount": 0}, "ck_planned_entries_actual_amount_positive"),
        ({"installment_number": 3, "installment_total": 2}, "ck_planned_entries_installment_range"),
        (
            {"installment_total": 121, "installment_number": 1},
            "ck_planned_entries_installment_range",
        ),
        ({"kind": PlannedKind.RECEIVABLE, "person": None}, "ck_planned_entries_receivable_person"),
    ],
)
def test_database_constraints(
    db: Session, make_user: Any, fields: dict[str, Any], constraint: str
) -> None:
    user = make_user()
    values: dict[str, Any] = {
        "workspace_id": workspace_of(db, user),
        "kind": PlannedKind.EXPENSE,
        "due_date": dt.date(2026, 12, 1),
        "description": "x",
        "expected_amount": 10,
        **fields,
    }
    db.add(PlannedEntry(**values))

    with pytest.raises(IntegrityError, match=constraint):
        db.flush()


def test_deleting_series_never_touches_other_users(
    client: TestClient, auth_headers: dict[str, str], db: Session, make_user: Any
) -> None:
    """Mesmo com o mesmo series_id (forçado aqui), a série de outra pessoa fica intacta."""
    mine = create(client, auth_headers, expected_amount="10", installment_total=2)
    stranger = make_user(email="estranho@example.com")
    db.add(
        PlannedEntry(
            workspace_id=workspace_of(db, stranger),
            kind=PlannedKind.EXPENSE,
            due_date=dt.date(2026, 12, 1),
            description="dele",
            expected_amount=10,
            series_id=mine["series_id"],
            installment_number=1,
            installment_total=2,
        )
    )
    db.commit()

    client.delete(
        f"/planning/entries/{mine['entries'][0]['id']}",
        params={"whole_series": "true"},
        headers=auth_headers,
    )

    assert db.query(PlannedEntry).filter_by(workspace_id=workspace_of(db, stranger)).count() == 1
