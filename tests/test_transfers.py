"""Transferências entre as contas da pessoa: sugerir os pares, marcar e tirar dos totais.

O caso de uso é a fatura do cartão paga pela conta corrente com os dois extratos
importados: as compras estão no cartão, e o pagamento não pode contar de novo.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.test_month_statement import transaction
from tests.test_planning import create, summary

Headers = dict[str, str]


@pytest.fixture
def card_id(client: TestClient, auth_headers: Headers) -> int:
    response = client.post(
        "/accounts", json={"name": "Cartão", "type": "credit_card"}, headers=auth_headers
    )
    return int(response.json()["id"])


def suggestions(client: TestClient, headers: Headers, **params: Any) -> Any:
    response = client.get("/transactions/transfers/suggestions", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def mark(client: TestClient, headers: Headers, *pairs: tuple[int, int]) -> Any:
    return client.post(
        "/transactions/transfers",
        json={"pairs": [{"outgoing_id": o, "incoming_id": i} for o, i in pairs]},
        headers=headers,
    )


def bill_paid(
    client: TestClient, headers: Headers, account_id: int, card_id: int
) -> tuple[Any, Any]:
    """O pagamento da fatura: sai da corrente e entra no cartão dois dias depois."""
    out = transaction(
        client, headers, account_id, "-1500", description="Pagamento fatura", date="2026-12-10"
    )
    inc = transaction(
        client, headers, card_id, "1500", description="Pagamento recebido", date="2026-12-12"
    )
    return out, inc


def test_suggests_the_card_bill(
    client: TestClient, auth_headers: Headers, account_id: int, card_id: int
) -> None:
    out, inc = bill_paid(client, auth_headers, account_id, card_id)
    transaction(client, auth_headers, card_id, "-1500", date="2026-12-11")  # mesma conta: não
    transaction(client, auth_headers, card_id, "1499", date="2026-12-11")  # valor diferente
    [pair] = suggestions(client, auth_headers)
    assert (pair["outgoing"]["id"], pair["incoming"]["id"]) == (out["id"], inc["id"])
    assert pair["days_apart"] == 2


def test_far_apart_or_used_are_not_suggested(
    client: TestClient, auth_headers: Headers, account_id: int, card_id: int
) -> None:
    transaction(client, auth_headers, account_id, "-300", date="2026-12-01")
    transaction(client, auth_headers, card_id, "300", date="2026-12-07")  # 6 dias
    entry = create(client, auth_headers, expected_amount="80")["entries"][0]
    paid = transaction(client, auth_headers, account_id, "-80")
    client.patch(
        f"/transactions/{paid['id']}", json={"planned_entry_id": entry["id"]}, headers=auth_headers
    )
    transaction(client, auth_headers, card_id, "80")  # a outra ponta já paga uma conta
    assert suggestions(client, auth_headers) == []


def test_each_transaction_in_one_pair_closest_first(
    client: TestClient, auth_headers: Headers, account_id: int, card_id: int
) -> None:
    far = transaction(client, auth_headers, account_id, "-200", date="2026-12-01")
    near = transaction(client, auth_headers, account_id, "-200", date="2026-12-04")
    inc = transaction(client, auth_headers, card_id, "200", date="2026-12-05")
    [pair] = suggestions(client, auth_headers)
    assert pair["outgoing"]["id"] == near["id"] != far["id"]
    assert pair["incoming"]["id"] == inc["id"]


def test_period_needs_one_side_inside(
    client: TestClient, auth_headers: Headers, account_id: int, card_id: int
) -> None:
    transaction(client, auth_headers, account_id, "-700", date="2026-11-29")
    transaction(client, auth_headers, card_id, "700", date="2026-12-02")
    december = {"start_date": "2026-12-01", "end_date": "2026-12-31"}
    october = {"start_date": "2026-10-01", "end_date": "2026-10-31"}
    assert len(suggestions(client, auth_headers, **december)) == 1
    assert suggestions(client, auth_headers, **october) == []


def test_marked_transfer_leaves_the_totals(
    client: TestClient, auth_headers: Headers, account_id: int, card_id: int
) -> None:
    out, inc = bill_paid(client, auth_headers, account_id, card_id)
    transaction(client, auth_headers, card_id, "-1500", description="Compras", date="2026-12-03")
    period = {"start_date": "2026-12-01", "end_date": "2026-12-31"}
    before = client.get("/reports/summary", params=period, headers=auth_headers).json()
    assert (before["income"], before["expenses"]) == ("1500.00", "3000.00")

    response = mark(client, auth_headers, (out["id"], inc["id"]))
    assert response.status_code == 200, response.text
    assert response.json() == {"marked": 2}

    after = client.get("/reports/summary", params=period, headers=auth_headers).json()
    assert (after["income"], after["expenses"]) == ("0.00", "1500.00")  # só as compras
    top = client.get("/reports/top-expenses", params=period, headers=auth_headers).json()
    assert [t["description"] for t in top["items"]] == ["Compras"]
    month = summary(client, auth_headers, "2026-12")
    assert (month["statement_income"], month["statement_expenses"]) == ("0.00", "1500.00")
    assert month["statement_count"] == 1
    # o saldo de cada conta continua com as duas pontas
    balances = {a["id"]: a["balance"] for a in client.get("/accounts", headers=auth_headers).json()}
    assert balances == {account_id: "-1500.00", card_id: "0.00"}
    assert client.get(f"/transactions/{out['id']}", headers=auth_headers).json()["is_transfer"]
    assert suggestions(client, auth_headers) == []


def test_transfer_leaves_budgets(
    client: TestClient,
    auth_headers: Headers,
    account_id: int,
    card_id: int,
    category_ids: dict[str, int],
) -> None:
    category = category_ids["Contas"]
    client.post(
        "/budgets", json={"category_id": category, "monthly_limit": "100"}, headers=auth_headers
    )
    out = transaction(client, auth_headers, account_id, "-500", category_id=category)
    inc = transaction(client, auth_headers, card_id, "500")
    mark(client, auth_headers, (out["id"], inc["id"]))
    [budget] = client.get(
        "/budgets/status", params={"month": "2026-12"}, headers=auth_headers
    ).json()["budgets"]
    assert budget["spent"] == "0.00"


@pytest.mark.parametrize(
    "case", ["same_account", "different_amount", "repeated", "wrong_sign", "unknown"]
)
def test_invalid_pairs_mark_nothing(
    client: TestClient, auth_headers: Headers, account_id: int, card_id: int, case: str
) -> None:
    out, inc = bill_paid(client, auth_headers, account_id, card_id)
    other_out = transaction(client, auth_headers, account_id, "-1500")
    odd = transaction(client, auth_headers, card_id, "99")
    good = (out["id"], inc["id"])
    bad = {
        "same_account": (
            other_out["id"],
            transaction(client, auth_headers, account_id, "1500")["id"],
        ),
        "different_amount": (other_out["id"], odd["id"]),
        "repeated": (other_out["id"], inc["id"]),
        "wrong_sign": (inc["id"], out["id"]),
        "unknown": (other_out["id"], 999_999),
    }[case]
    pairs = [bad] if case == "wrong_sign" else [good, bad]
    response = mark(client, auth_headers, *pairs)
    assert response.status_code == 422, response.text
    assert not client.get(f"/transactions/{out['id']}", headers=auth_headers).json()["is_transfer"]


def test_other_workspace_cannot_mark(
    client: TestClient, auth_headers: Headers, other_headers: Headers, account_id: int, card_id: int
) -> None:
    out, inc = bill_paid(client, auth_headers, account_id, card_id)
    assert mark(client, other_headers, (out["id"], inc["id"])).status_code == 422
    assert suggestions(client, other_headers) == []


def test_linked_transaction_cannot_be_a_transfer(
    client: TestClient, auth_headers: Headers, account_id: int, card_id: int
) -> None:
    out, inc = bill_paid(client, auth_headers, account_id, card_id)
    entry = create(client, auth_headers, expected_amount="1500")["entries"][0]
    client.patch(
        f"/transactions/{out['id']}", json={"planned_entry_id": entry["id"]}, headers=auth_headers
    )
    assert mark(client, auth_headers, (out["id"], inc["id"])).status_code == 409
    patched = client.patch(
        f"/transactions/{out['id']}", json={"is_transfer": True}, headers=auth_headers
    )
    assert patched.status_code == 409


def test_patch_marks_and_unmarks_one_side(
    client: TestClient, auth_headers: Headers, account_id: int
) -> None:
    """Só um extrato importado: dá para marcar uma ponta (ex.: guardar na poupança)."""
    tx = transaction(client, auth_headers, account_id, "-400", description="Poupança")
    url = f"/transactions/{tx['id']}"
    assert client.patch(url, json={"is_transfer": True}, headers=auth_headers).json()["is_transfer"]
    month = summary(client, auth_headers, "2026-12")
    assert month["statement_expenses"] == "0.00"
    # transferência não paga conta do mês
    entry = create(client, auth_headers, expected_amount="400")["entries"][0]
    linked = client.patch(url, json={"planned_entry_id": entry["id"]}, headers=auth_headers)
    assert linked.status_code == 409
    assert client.patch(url, json={"is_transfer": None}, headers=auth_headers).status_code == 422
    back = client.patch(url, json={"is_transfer": False}, headers=auth_headers).json()
    assert back["is_transfer"] is False
    assert summary(client, auth_headers, "2026-12")["statement_expenses"] == "400.00"


def test_export_labels_transfers(
    client: TestClient, auth_headers: Headers, account_id: int, card_id: int
) -> None:
    from app.services.exports import TRANSFER

    out, inc = bill_paid(client, auth_headers, account_id, card_id)
    mark(client, auth_headers, (out["id"], inc["id"]))
    response = client.get(
        "/reports/export",
        params={"format": "xlsx", "start_date": "2026-12-01", "end_date": "2026-12-31"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    import io

    import pandas as pd

    sheets = pd.read_excel(io.BytesIO(response.content), sheet_name=None)
    frame = next(f for f in sheets.values() if "Conta" in f.columns)
    assert set(frame["Categoria"]) == {TRANSFER}
