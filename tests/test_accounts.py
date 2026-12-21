from fastapi.testclient import TestClient


def test_create_and_list_accounts(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = client.post(
        "/accounts", json={"name": "  Inter  ", "type": "savings"}, headers=auth_headers
    )
    client.post("/accounts", json={"name": "Carteira", "type": "cash"}, headers=auth_headers)

    assert created.status_code == 201
    assert created.json()["name"] == "Inter"
    assert created.json()["balance"] == "0.00"
    names = [a["name"] for a in client.get("/accounts", headers=auth_headers).json()]
    assert names == ["Carteira", "Inter"]


def test_account_balance_is_sum_of_transactions(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    for amount in ["5000.00", "-1200.50", "-89.90"]:
        client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "date": "2026-11-05",
                "description": "x",
                "amount": amount,
            },
            headers=auth_headers,
        )

    response = client.get(f"/accounts/{account_id}", headers=auth_headers)

    assert response.json()["balance"] == "3709.60"


def test_duplicate_account_name_returns_409(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    response = client.post("/accounts", json={"name": "Nubank"}, headers=auth_headers)

    assert response.status_code == 409


def test_same_account_name_allowed_for_different_users(
    client: TestClient, other_headers: dict[str, str], account_id: int
) -> None:
    response = client.post("/accounts", json={"name": "Nubank"}, headers=other_headers)

    assert response.status_code == 201


def test_invalid_account_type_returns_422(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.post("/accounts", json={"name": "X", "type": "bitcoin"}, headers=auth_headers)

    assert response.status_code == 422


def test_update_account(client: TestClient, auth_headers: dict[str, str], account_id: int) -> None:
    response = client.patch(
        f"/accounts/{account_id}", json={"name": "Nubank PJ"}, headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Nubank PJ"
    assert response.json()["type"] == "checking"


def test_rename_to_existing_name_returns_409(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    client.post("/accounts", json={"name": "Inter"}, headers=auth_headers)

    response = client.patch(f"/accounts/{account_id}", json={"name": "Inter"}, headers=auth_headers)

    assert response.status_code == 409


def test_delete_empty_account(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    response = client.delete(f"/accounts/{account_id}", headers=auth_headers)

    assert response.status_code == 204
    assert client.get(f"/accounts/{account_id}", headers=auth_headers).status_code == 404


def test_delete_account_with_transactions_returns_409(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    client.post(
        "/transactions",
        json={"account_id": account_id, "date": "2026-11-05", "description": "x", "amount": "-1"},
        headers=auth_headers,
    )

    response = client.delete(f"/accounts/{account_id}", headers=auth_headers)

    assert response.status_code == 409


def test_accounts_require_auth(client: TestClient) -> None:
    assert client.get("/accounts").status_code == 401


def test_cannot_access_other_users_account(
    client: TestClient, other_headers: dict[str, str], account_id: int
) -> None:
    assert client.get(f"/accounts/{account_id}", headers=other_headers).status_code == 404
    assert (
        client.patch(
            f"/accounts/{account_id}", json={"name": "hack"}, headers=other_headers
        ).status_code
        == 404
    )
    assert client.delete(f"/accounts/{account_id}", headers=other_headers).status_code == 404
    assert client.get("/accounts", headers=other_headers).json() == []
