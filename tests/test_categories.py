from fastapi.testclient import TestClient

from app.services.categories import DEFAULT_CATEGORIES


def test_new_user_gets_default_categories(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/categories", headers=auth_headers)

    assert response.status_code == 200
    names = {c["name"] for c in response.json()}
    assert names == {name for name, _ in DEFAULT_CATEGORIES}


def test_create_category(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.post(
        "/categories", json={"name": "Pets", "kind": "expense"}, headers=auth_headers
    )

    assert response.status_code == 201
    assert response.json()["name"] == "Pets"


def test_duplicate_category_returns_409(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.post("/categories", json={"name": "Mercado"}, headers=auth_headers)

    assert response.status_code == 409


def test_update_category(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    response = client.patch(
        f"/categories/{category_ids['Lazer']}",
        json={"name": "Lazer e cultura"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Lazer e cultura"


def test_delete_category_keeps_transactions_uncategorized(
    client: TestClient,
    auth_headers: dict[str, str],
    account_id: int,
    category_ids: dict[str, int],
) -> None:
    created = client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "category_id": category_ids["Lazer"],
            "date": "2026-11-05",
            "description": "Cinema",
            "amount": "-40.00",
        },
        headers=auth_headers,
    ).json()

    response = client.delete(f"/categories/{category_ids['Lazer']}", headers=auth_headers)

    assert response.status_code == 204
    transaction = client.get(f"/transactions/{created['id']}", headers=auth_headers).json()
    assert transaction["category_id"] is None


def test_cannot_touch_other_users_category(
    client: TestClient, other_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    category_id = category_ids["Lazer"]

    assert (
        client.patch(
            f"/categories/{category_id}", json={"name": "x"}, headers=other_headers
        ).status_code
        == 404
    )
    assert client.delete(f"/categories/{category_id}", headers=other_headers).status_code == 404
