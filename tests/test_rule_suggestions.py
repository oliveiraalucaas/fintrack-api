from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.services.rule_suggestions import merchant_key


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("PETZ LOJA 12", "petz"),
        ("Compra no débito - IFOOD *RESTAURANTE", "ifood"),
        ("Pagamento de boleto efetuado - ESCOLA ABC", "escola"),
        ("PIX ENVIADO - Joao da Silva", "joao"),
        ("LOJA 123 DA ESQUINA", "esquina"),
        ("12345 678", None),
        ("  ", None),
    ],
)
def test_merchant_key(description: str, expected: str | None) -> None:
    assert merchant_key(description) == expected


@pytest.fixture
def manual(client: TestClient, auth_headers: dict[str, str], account_id: int):  # type: ignore[no-untyped-def]
    def _manual(description: str, category_id: int, amount: str = "-50") -> dict[str, Any]:
        response = client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "category_id": category_id,
                "date": "2026-11-10",
                "description": description,
                "amount": amount,
            },
            headers=auth_headers,
        )
        assert response.status_code == 201
        return dict(response.json())

    return _manual


def suggestions(client: TestClient, headers: dict[str, str]) -> list[dict[str, Any]]:
    response = client.get("/rules/suggestions", headers=headers)
    assert response.status_code == 200
    return list(response.json())


def test_suggests_rule_from_repeated_manual_categorization(
    client: TestClient,
    auth_headers: dict[str, str],
    manual,
    category_ids: dict[str, int],  # type: ignore[no-untyped-def]
) -> None:
    pets = client.post("/categories", json={"name": "Pets"}, headers=auth_headers).json()
    for loja in ("12", "31", "7", "7"):
        manual(f"PETZ LOJA {loja}", pets["id"])

    result = suggestions(client, auth_headers)

    assert result == [
        {
            "pattern": "petz",
            "match_type": "word",
            "category_id": pets["id"],
            "category_name": "Pets",
            "occurrences": 4,
            "examples": ["PETZ LOJA 12", "PETZ LOJA 31", "PETZ LOJA 7"],
        }
    ]


def test_accepting_suggestion_removes_it_and_recategorizes(
    client: TestClient,
    auth_headers: dict[str, str],
    manual,
    account_id: int,  # type: ignore[no-untyped-def]
) -> None:
    pets = client.post("/categories", json={"name": "Pets"}, headers=auth_headers).json()
    manual("PETZ LOJA 1", pets["id"])
    manual("PETZ LOJA 2", pets["id"])
    new = client.post(
        "/transactions",
        json={
            "account_id": account_id,
            "date": "2026-11-11",
            "description": "PETZ LOJA 3",
            "amount": "-9",
        },
        headers=auth_headers,
    ).json()
    assert new["category_id"] is None

    suggestion = suggestions(client, auth_headers)[0]
    payload = {k: suggestion[k] for k in ("pattern", "match_type", "category_id")}
    assert client.post("/rules", json=payload, headers=auth_headers).status_code == 201
    client.post("/transactions/recategorize", headers=auth_headers)

    assert suggestions(client, auth_headers) == []
    after = client.get(f"/transactions/{new['id']}", headers=auth_headers).json()
    assert after["category_id"] == pets["id"]


def test_single_occurrence_is_not_suggested(
    client: TestClient,
    auth_headers: dict[str, str],
    manual,
    category_ids: dict[str, int],  # type: ignore[no-untyped-def]
) -> None:
    manual("PADOCA DO ZE", category_ids["Alimentação"])

    assert suggestions(client, auth_headers) == []


def test_conflicting_categories_are_not_suggested(
    client: TestClient,
    auth_headers: dict[str, str],
    manual,
    category_ids: dict[str, int],  # type: ignore[no-untyped-def]
) -> None:
    for category in ("Compras", "Compras", "Lazer", "Lazer"):
        manual("MAGAZINE XYZ", category_ids[category])

    assert suggestions(client, auth_headers) == []


def test_majority_above_80_percent_is_suggested(
    client: TestClient,
    auth_headers: dict[str, str],
    manual,
    category_ids: dict[str, int],  # type: ignore[no-untyped-def]
) -> None:
    for category in ["Compras"] * 4 + ["Lazer"]:
        manual("MAGAZINE XYZ", category_ids[category])

    [suggestion] = suggestions(client, auth_headers)

    assert (suggestion["pattern"], suggestion["occurrences"]) == ("magazine", 4)
    assert suggestion["category_id"] == category_ids["Compras"]


def test_manual_choices_already_covered_by_rules_are_ignored(
    client: TestClient,
    auth_headers: dict[str, str],
    manual,
    category_ids: dict[str, int],  # type: ignore[no-untyped-def]
) -> None:
    # a regra padrão é ("ifood", contains): sem esta checagem viraria a sugestão ("ifood", word)
    manual("IFOOD *RESTAURANTE", category_ids["Alimentação"])
    manual("IFOOD *LANCHES", category_ids["Alimentação"])

    assert suggestions(client, auth_headers) == []


def test_existing_rule_with_same_pattern_is_not_suggested_again(
    client: TestClient,
    auth_headers: dict[str, str],
    manual,
    category_ids: dict[str, int],  # type: ignore[no-untyped-def]
) -> None:
    """Uber em Viagem contradiz a regra padrão 'uber'; a saída é editar a regra, não criar outra."""
    manual("UBER *TRIP", category_ids["Viagem"])
    manual("UBER *TRIP", category_ids["Viagem"])

    assert suggestions(client, auth_headers) == []


def test_rule_categorized_transactions_are_ignored(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    for _ in range(3):
        client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "date": "2026-11-10",
                "description": "Netflix",
                "amount": "-40",
            },
            headers=auth_headers,
        )

    assert suggestions(client, auth_headers) == []


def test_suggestions_are_per_user(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    manual,  # type: ignore[no-untyped-def]
    category_ids: dict[str, int],
) -> None:
    manual("PADOCA DO ZE", category_ids["Alimentação"])
    manual("PADOCA DO ZE", category_ids["Alimentação"])

    assert len(suggestions(client, auth_headers)) == 1
    assert suggestions(client, other_headers) == []


def test_transactions_from_a_deleted_rule_are_not_manual(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    rule = client.post(
        "/rules",
        json={
            "category_id": category_ids["Alimentação"],
            "pattern": "padoca",
            "match_type": "word",
        },
        headers=auth_headers,
    ).json()
    for _ in range(2):
        client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "date": "2026-11-10",
                "description": "PADOCA",
                "amount": "-5",
            },
            headers=auth_headers,
        )
    client.delete(f"/rules/{rule['id']}", headers=auth_headers)

    assert suggestions(client, auth_headers) == []


def test_descriptions_without_merchant_are_skipped(
    client: TestClient,
    auth_headers: dict[str, str],
    manual,
    category_ids: dict[str, int],  # type: ignore[no-untyped-def]
) -> None:
    manual("123 456", category_ids["Compras"])
    manual("123 456", category_ids["Compras"])

    assert suggestions(client, auth_headers) == []
