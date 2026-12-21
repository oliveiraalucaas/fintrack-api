from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.services.default_rules import DEFAULT_RULES

FIXTURES = Path(__file__).parent / "fixtures"


def _post_tx(client: TestClient, headers: dict[str, str], **payload: Any) -> dict[str, Any]:
    response = client.post("/transactions", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_new_user_gets_default_rules(client: TestClient, auth_headers: dict[str, str]) -> None:
    rules = client.get("/rules", headers=auth_headers).json()

    assert len(rules) == len(DEFAULT_RULES)


def test_manual_transaction_is_auto_categorized(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    tx = _post_tx(
        client,
        auth_headers,
        account_id=account_id,
        date="2026-11-01",
        description="UBER *TRIP HELP.UBER.COM",
        amount="-23.10",
    )

    assert tx["category_id"] == category_ids["Transporte"]
    assert tx["categorized_by"] == "rule"


def test_explicit_category_is_manual_and_explicit_null_disables_rules(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    base = {"account_id": account_id, "date": "2026-11-01", "amount": "-10"}

    chosen = _post_tx(
        client, auth_headers, **base, description="Uber", category_id=category_ids["Lazer"]
    )
    without = _post_tx(client, auth_headers, **base, description="Uber", category_id=None)

    assert (chosen["category_id"], chosen["categorized_by"]) == (category_ids["Lazer"], "manual")
    assert (without["category_id"], without["categorized_by"]) == (None, "manual")


def test_import_categorizes_transactions(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    client.post(
        "/imports",
        files={"file": ("x.csv", (FIXTURES / "nubank_conta.csv").read_bytes())},
        data={"account_id": str(account_id)},
        headers=auth_headers,
    )

    items = client.get("/transactions", headers=auth_headers).json()["items"]
    by_description = {t["description"]: t["category_id"] for t in items}

    names = {v: k for k, v in category_ids.items()}
    assert {d: names.get(c) for d, c in by_description.items()} == {
        "Transferência recebida - ACME LTDA": None,
        "Compra no débito - IFOOD *RESTAURANTE": "Alimentação",
        "Compra no débito - UBER *TRIP": "Transporte",
        "Pagamento de boleto efetuado - IMOBILIARIA EXEMPLO": "Moradia",
        "Compra no débito - NETFLIX.COM": "Assinaturas",
    }


def test_editing_description_reapplies_rules_unless_manual(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    tx = _post_tx(
        client,
        auth_headers,
        account_id=account_id,
        date="2026-11-01",
        description="Compra qualquer",
        amount="-10",
    )
    assert tx["category_id"] is None

    edited = client.patch(
        f"/transactions/{tx['id']}", json={"description": "Drogaria X"}, headers=auth_headers
    ).json()
    assert edited["category_id"] == category_ids["Saúde"]

    manual = client.patch(
        f"/transactions/{tx['id']}",
        json={"category_id": category_ids["Compras"]},
        headers=auth_headers,
    ).json()
    assert manual["categorized_by"] == "manual"

    after = client.patch(
        f"/transactions/{tx['id']}", json={"description": "Uber"}, headers=auth_headers
    ).json()
    assert after["category_id"] == category_ids["Compras"]


def test_create_rule_and_recategorize(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    base = {"account_id": account_id, "date": "2026-11-01", "amount": "-80"}
    petshop = _post_tx(client, auth_headers, **base, description="PETZ LOJA 12")
    manual = _post_tx(
        client,
        auth_headers,
        **base,
        description="PETZ LOJA 13",
        category_id=category_ids["Compras"],
    )
    pets = client.post("/categories", json={"name": "Pets"}, headers=auth_headers).json()

    created = client.post(
        "/rules",
        json={"category_id": pets["id"], "pattern": "  PETZ ", "match_type": "word"},
        headers=auth_headers,
    )
    assert created.status_code == 201
    assert created.json()["pattern"] == "petz"

    result = client.post("/transactions/recategorize", headers=auth_headers).json()

    assert result["updated"] == 1
    after = client.get(f"/transactions/{petshop['id']}", headers=auth_headers).json()
    assert (after["category_id"], after["categorized_by"]) == (pets["id"], "rule")
    untouched = client.get(f"/transactions/{manual['id']}", headers=auth_headers).json()
    assert untouched["category_id"] == category_ids["Compras"]


def test_recategorize_scope_automatic_updates_rule_categorized(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    tx = _post_tx(
        client,
        auth_headers,
        account_id=account_id,
        date="2026-11-01",
        description="Uber",
        amount="-10",
    )
    uber_rule = next(
        r for r in client.get("/rules", headers=auth_headers).json() if r["pattern"] == "uber"
    )
    client.patch(
        f"/rules/{uber_rule['id']}",
        json={"category_id": category_ids["Viagem"]},
        headers=auth_headers,
    )

    default_scope = client.post("/transactions/recategorize", headers=auth_headers).json()
    automatic = client.post(
        "/transactions/recategorize", json={"scope": "automatic"}, headers=auth_headers
    ).json()

    assert default_scope["updated"] == 0
    assert automatic["updated"] == 1
    after = client.get(f"/transactions/{tx['id']}", headers=auth_headers).json()
    assert after["category_id"] == category_ids["Viagem"]


def test_recategorize_respects_period(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    base = {"account_id": account_id, "amount": "-10", "description": "Coisa Z"}
    _post_tx(client, auth_headers, **base, date="2026-10-01")
    _post_tx(client, auth_headers, **base, date="2026-11-01")
    category = client.post("/categories", json={"name": "Z"}, headers=auth_headers).json()
    client.post(
        "/rules", json={"category_id": category["id"], "pattern": "coisa z"}, headers=auth_headers
    )

    result = client.post(
        "/transactions/recategorize",
        json={"start_date": "2026-10-15", "end_date": "2026-11-30"},
        headers=auth_headers,
    ).json()

    assert result == {"examined": 1, "updated": 1}


def test_deleting_rule_and_category(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    rules_before = client.get("/rules", headers=auth_headers).json()
    some_rule = rules_before[0]

    assert client.delete(f"/rules/{some_rule['id']}", headers=auth_headers).status_code == 204
    client.delete(f"/categories/{category_ids['Assinaturas']}", headers=auth_headers)

    remaining = client.get("/rules", headers=auth_headers).json()
    assert some_rule["id"] not in {r["id"] for r in remaining}
    assert all(r["category_id"] != category_ids["Assinaturas"] for r in remaining)


def test_rule_test_endpoint(
    client: TestClient, auth_headers: dict[str, str], category_ids: dict[str, int]
) -> None:
    hit = client.post(
        "/rules/test",
        json={"description": "SPOTIFY P1234", "amount": "-19.90"},
        headers=auth_headers,
    ).json()
    miss = client.post(
        "/rules/test",
        json={"description": "SPOTIFY P1234", "amount": "19.90"},
        headers=auth_headers,
    ).json()

    assert hit["matched"] is True
    assert hit["category_id"] == category_ids["Assinaturas"]
    assert miss == {"matched": False, "rule_id": None, "category_id": None}


def test_rule_validation_and_conflicts(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    category_ids: dict[str, int],
) -> None:
    other_category = client.get("/categories", headers=other_headers).json()[0]["id"]
    payload = {"category_id": category_ids["Lazer"], "pattern": "Teatro"}

    assert client.post("/rules", json=payload, headers=auth_headers).status_code == 201
    assert client.post("/rules", json=payload, headers=auth_headers).status_code == 409
    assert (
        client.post(
            "/rules", json={**payload, "pattern": "TEATRO"}, headers=auth_headers
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/rules", json={**payload, "category_id": other_category}, headers=auth_headers
        ).status_code
        == 422
    )
    assert (
        client.post("/rules", json={**payload, "pattern": "x"}, headers=auth_headers).status_code
        == 422
    )
    assert (
        client.post(
            "/rules", json={**payload, "match_type": "regex"}, headers=auth_headers
        ).status_code
        == 422
    )


def test_update_rule_validations(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    category_ids: dict[str, int],
) -> None:
    rule = client.post(
        "/rules",
        json={"category_id": category_ids["Lazer"], "pattern": "Teatro"},
        headers=auth_headers,
    ).json()
    other_category = client.get("/categories", headers=other_headers).json()[0]["id"]

    renamed = client.patch(
        f"/rules/{rule['id']}", json={"pattern": "Ópera", "priority": 5}, headers=auth_headers
    )
    assert renamed.json()["pattern"] == "opera"
    assert renamed.json()["priority"] == 5
    assert (
        client.patch(
            f"/rules/{rule['id']}", json={"category_id": other_category}, headers=auth_headers
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/rules/{rule['id']}",
            json={"pattern": "uber", "match_type": "word"},
            headers=auth_headers,
        ).status_code
        == 409
    )


def test_rules_are_isolated_per_user(
    client: TestClient, auth_headers: dict[str, str], other_headers: dict[str, str]
) -> None:
    my_rule = client.get("/rules", headers=auth_headers).json()[0]

    assert (
        client.patch(
            f"/rules/{my_rule['id']}", json={"priority": 1}, headers=other_headers
        ).status_code
        == 404
    )
    assert client.delete(f"/rules/{my_rule['id']}", headers=other_headers).status_code == 404
    other_ids = {r["id"] for r in client.get("/rules", headers=other_headers).json()}
    assert my_rule["id"] not in other_ids


def test_recategorize_only_touches_own_transactions(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    account_id: int,
) -> None:
    other_account = client.post("/accounts", json={"name": "B"}, headers=other_headers).json()
    _post_tx(
        client,
        other_headers,
        account_id=other_account["id"],
        date="2026-11-01",
        description="Algo sem regra",
        amount="-5",
    )

    result = client.post("/transactions/recategorize", headers=auth_headers).json()

    assert result["examined"] == 0


def test_other_users_rules_are_not_applied(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    account_id: int,
) -> None:
    other_category = client.get("/categories", headers=other_headers).json()[0]["id"]
    client.post(
        "/rules",
        json={"category_id": other_category, "pattern": "segredo do bruno"},
        headers=other_headers,
    )

    tx = _post_tx(
        client,
        auth_headers,
        account_id=account_id,
        date="2026-11-01",
        description="SEGREDO DO BRUNO",
        amount="-1",
    )

    assert tx["category_id"] is None
