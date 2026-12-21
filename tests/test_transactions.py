from typing import Any

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def create_tx(client: TestClient, auth_headers: dict[str, str], account_id: int):  # type: ignore[no-untyped-def]
    def _create(**overrides: Any) -> dict[str, Any]:
        payload = {
            "account_id": account_id,
            "date": "2026-11-10",
            "description": "Compra",
            "amount": "-10.00",
            **overrides,
        }
        response = client.post("/transactions", json=payload, headers=auth_headers)
        assert response.status_code == 201, response.text
        return dict(response.json())

    return _create


# ---------- criação e validação ----------


def test_create_transaction(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    response = client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "category_id": category_ids["Mercado"],
            "date": "2026-11-10",
            "description": "  Supermercado Dia  ",
            "amount": "-235.47",
            "notes": "compra do mês",
        },
        headers=auth_headers,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["description"] == "Supermercado Dia"
    assert body["amount"] == "-235.47"
    assert body["category_id"] == category_ids["Mercado"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("amount", "0"),
        ("amount", "10.123"),
        ("amount", "abc"),
        ("description", "   "),
        ("date", "2026-13-01"),
    ],
    ids=["zero", "3-casas", "texto", "descricao-vazia", "data-invalida"],
)
def test_create_transaction_validation(
    client: TestClient, auth_headers: dict[str, str], account_id: int, field: str, value: str
) -> None:
    payload = {"account_id": account_id, "date": "2026-11-10", "description": "x", "amount": "-1"}
    payload[field] = value

    response = client.post("/transactions", json=payload, headers=auth_headers)

    assert response.status_code == 422


def test_create_with_other_users_account_returns_422(
    client: TestClient, other_headers: dict[str, str], account_id: int
) -> None:
    response = client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2026-11-10", "description": "x", "amount": "-1"},
        headers=other_headers,
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "account_id não corresponde a uma conta sua"


def test_create_with_other_users_category_returns_422(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    account_id: int,
) -> None:
    other_category = client.get("/categories", headers=other_headers).json()[0]["id"]

    response = client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "category_id": other_category,
            "date": "2026-11-10",
            "description": "x",
            "amount": "-1",
        },
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "category_id não corresponde a uma categoria sua"


# ---------- leitura, edição e remoção ----------


def test_get_update_delete_transaction(
    client: TestClient,
    auth_headers: dict[str, str],
    create_tx,
    category_ids: dict[str, int],  # type: ignore[no-untyped-def]
) -> None:
    tx = create_tx(category_id=category_ids["Lazer"])

    assert client.get(f"/transactions/{tx['id']}", headers=auth_headers).json() == tx

    updated = client.patch(
        f"/transactions/{tx['id']}",
        json={"amount": "-12.34", "category_id": None},
        headers=auth_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["amount"] == "-12.34"
    assert updated.json()["category_id"] is None
    assert updated.json()["description"] == "Compra"

    assert client.delete(f"/transactions/{tx['id']}", headers=auth_headers).status_code == 204
    assert client.get(f"/transactions/{tx['id']}", headers=auth_headers).status_code == 404


@pytest.mark.parametrize("field", ["account_id", "date", "description", "amount"])
def test_update_rejects_null_on_required_fields(
    client: TestClient,
    auth_headers: dict[str, str],
    create_tx,
    field: str,  # type: ignore[no-untyped-def]
) -> None:
    tx = create_tx()

    response = client.patch(f"/transactions/{tx['id']}", json={field: None}, headers=auth_headers)

    assert response.status_code == 422


def test_update_rejects_moving_to_other_users_account(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    create_tx,  # type: ignore[no-untyped-def]
) -> None:
    tx = create_tx()
    other_account = client.post("/accounts", json={"name": "Dele"}, headers=other_headers).json()

    response = client.patch(
        f"/transactions/{tx['id']}", json={"account_id": other_account["id"]}, headers=auth_headers
    )

    assert response.status_code == 422


def test_cannot_access_other_users_transaction(
    client: TestClient,
    other_headers: dict[str, str],
    create_tx,  # type: ignore[no-untyped-def]
) -> None:
    tx = create_tx()

    assert client.get(f"/transactions/{tx['id']}", headers=other_headers).status_code == 404
    assert (
        client.patch(
            f"/transactions/{tx['id']}", json={"amount": "-1"}, headers=other_headers
        ).status_code
        == 404
    )
    assert client.delete(f"/transactions/{tx['id']}", headers=other_headers).status_code == 404
    assert client.get("/transactions", headers=other_headers).json()["total"] == 0


# ---------- listagem e filtros ----------


@pytest.fixture
def sample(create_tx, category_ids: dict[str, int]) -> dict[str, dict[str, Any]]:  # type: ignore[no-untyped-def]
    return {
        "salario": create_tx(
            date="2026-10-05",
            description="Salário ACME",
            amount="5000.00",
            category_id=category_ids["Salário"],
        ),
        "ifood": create_tx(
            date="2026-10-12",
            description="IFOOD *Restaurante",
            amount="-58.90",
            category_id=category_ids["Alimentação"],
        ),
        "uber": create_tx(
            date="2026-11-01", description="Uber trip", amount="-23.10", category_id=None
        ),
        "mercado": create_tx(
            date="2026-11-15",
            description="Mercado 100%",
            amount="-310.00",
            category_id=category_ids["Mercado"],
        ),
    }


def _ids(response: Any) -> list[int]:
    return [t["id"] for t in response.json()["items"]]


def test_list_is_ordered_newest_first(
    client: TestClient, auth_headers: dict[str, str], sample: dict[str, dict[str, Any]]
) -> None:
    response = client.get("/transactions", headers=auth_headers)

    assert response.json()["total"] == 4
    assert _ids(response) == [sample[k]["id"] for k in ["mercado", "uber", "ifood", "salario"]]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"start_date": "2026-11-01"}, ["mercado", "uber"]),
        ({"end_date": "2026-10-12"}, ["ifood", "salario"]),
        ({"start_date": "2026-10-06", "end_date": "2026-11-01"}, ["uber", "ifood"]),
        ({"kind": "income"}, ["salario"]),
        ({"kind": "expense"}, ["mercado", "uber", "ifood"]),
        ({"uncategorized": "true"}, ["uber"]),
        ({"uncategorized": "false"}, ["mercado", "ifood", "salario"]),
        ({"search": "ifood"}, ["ifood"]),
        ({"search": "100%"}, ["mercado"]),
        ({"search": "%"}, ["mercado"]),
    ],
)
def test_list_filters(
    client: TestClient,
    auth_headers: dict[str, str],
    sample: dict[str, dict[str, Any]],
    params: dict[str, str],
    expected: list[str],
) -> None:
    response = client.get("/transactions", params=params, headers=auth_headers)

    assert response.status_code == 200
    assert _ids(response) == [sample[k]["id"] for k in expected]
    assert response.json()["total"] == len(expected)


def test_filter_by_category_and_account(
    client: TestClient,
    auth_headers: dict[str, str],
    sample: dict[str, dict[str, Any]],
    category_ids: dict[str, int],
    account_id: int,
) -> None:
    by_category = client.get(
        "/transactions", params={"category_id": category_ids["Mercado"]}, headers=auth_headers
    )
    by_account = client.get(
        "/transactions", params={"account_id": account_id}, headers=auth_headers
    )

    assert _ids(by_category) == [sample["mercado"]["id"]]
    assert by_account.json()["total"] == 4


def test_pagination(
    client: TestClient, auth_headers: dict[str, str], sample: dict[str, dict[str, Any]]
) -> None:
    response = client.get("/transactions", params={"limit": 2, "offset": 1}, headers=auth_headers)

    body = response.json()
    assert body["total"] == 4
    assert body["limit"] == 2
    assert body["offset"] == 1
    assert _ids(response) == [sample["uber"]["id"], sample["ifood"]["id"]]


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"start_date": "2026-12-01", "end_date": "2026-11-01"},
        {"kind": "outro"},
        {"filtro_inexistente": "1"},
    ],
)
def test_invalid_list_params_return_422(
    client: TestClient, auth_headers: dict[str, str], params: dict[str, Any]
) -> None:
    response = client.get("/transactions", params=params, headers=auth_headers)

    assert response.status_code == 422


def test_update_rejects_zero_amount(
    client: TestClient,
    auth_headers: dict[str, str],
    create_tx,  # type: ignore[no-untyped-def]
) -> None:
    tx = create_tx()

    response = client.patch(f"/transactions/{tx['id']}", json={"amount": "0"}, headers=auth_headers)

    assert response.status_code == 422
