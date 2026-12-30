"""O resumo do mês soma o extrato: transações soltas entram como gasto ou receita avulsa.

Uma transação ligada a um lançamento (a conta que ela pagou) não soma de novo: ela só marca
o lançamento como pago, com o valor dela.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.test_planning import create, summary


def transaction(
    client: TestClient, headers: dict[str, str], account_id: int, amount: str, **extra: Any
) -> Any:
    body = {
        "account_id": account_id,
        "date": "2026-12-12",
        "description": "Mercado",
        "amount": amount,
        **extra,
    }
    response = client.post("/transactions", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def link(client: TestClient, headers: dict[str, str], tx_id: int, entry_id: int | None) -> Any:
    return client.patch(
        f"/transactions/{tx_id}", json={"planned_entry_id": entry_id}, headers=headers
    )


def test_loose_transactions_enter_the_month(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    create(client, auth_headers, expected_amount="1000")  # conta prevista
    create(client, auth_headers, kind="income", description="Freela", expected_amount="300")
    transaction(client, auth_headers, account_id, "-80.50")
    transaction(client, auth_headers, account_id, "-19.50", description="Padaria")
    transaction(client, auth_headers, account_id, "200", description="Pix recebido")
    transaction(client, auth_headers, account_id, "-999", date="2026-11-30")  # outro mês

    data = summary(client, auth_headers, "2026-12")

    assert data["extra_income"] == "300.00"
    assert data["statement_income"] == "200.00"
    assert data["statement_expenses"] == "100.00"
    assert data["statement_count"] == 3
    assert data["total_income"] == "500.00"  # sem salário: extras + extrato
    assert data["expenses_total"] == "1100.00"
    assert data["expenses_expected"] == "1100.00"  # o gasto avulso já aconteceu
    assert data["expenses_pending"] == "1000.00"  # só a conta prevista está pendente
    assert data["current_balance"] == "-600.00"
    assert "2026-11" in data["available_months"]  # mês só com extrato também aparece
    evolution = {m["month"]: m["balance"] for m in data["balance_evolution"]}
    assert evolution["2026-11"] == "-999.00"
    assert evolution["2026-12"] == "-600.00"


def test_linking_marks_the_entry_paid_and_counts_once(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, description="Aluguel", expected_amount="1500")["entries"]
    pix = transaction(client, auth_headers, account_id, "-1480", description="Pix aluguel")

    response = link(client, auth_headers, pix["id"], rent["id"])

    assert response.status_code == 200, response.text
    assert response.json()["planned_entry_id"] == rent["id"]
    data = summary(client, auth_headers, "2026-12")
    [entry] = data["expenses"]
    assert (entry["status"], entry["actual_amount"]) == ("paid", "1480.00")
    assert data["statement_count"] == 0
    assert data["expenses_total"] == "1480.00"  # uma vez só, pelo lançamento


def test_changing_a_linked_amount_updates_the_entry(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, expected_amount="1500")["entries"]
    pix = transaction(client, auth_headers, account_id, "-1480")
    link(client, auth_headers, pix["id"], rent["id"])

    client.patch(f"/transactions/{pix['id']}", json={"amount": "-1490"}, headers=auth_headers)

    [entry] = summary(client, auth_headers, "2026-12")["expenses"]
    assert entry["actual_amount"] == "1490.00"


def test_unlinking_keeps_the_entry_and_the_transaction_counts_again(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, expected_amount="1500")["entries"]
    pix = transaction(client, auth_headers, account_id, "-1480")
    link(client, auth_headers, pix["id"], rent["id"])

    response = link(client, auth_headers, pix["id"], None)

    assert response.json()["planned_entry_id"] is None
    data = summary(client, auth_headers, "2026-12")
    assert data["expenses"][0]["status"] == "paid"  # soltar não desfaz o pagamento
    assert data["statement_expenses"] == "1480.00"


def test_deleting_the_entry_frees_the_transaction(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, expected_amount="1500")["entries"]
    pix = transaction(client, auth_headers, account_id, "-1480")
    link(client, auth_headers, pix["id"], rent["id"])

    client.delete(f"/planning/entries/{rent['id']}", headers=auth_headers)

    assert (
        client.get(f"/transactions/{pix['id']}", headers=auth_headers).json()["planned_entry_id"]
        is None
    )
    assert summary(client, auth_headers, "2026-12")["statement_expenses"] == "1480.00"


@pytest.mark.parametrize(
    ("kind", "amount"),
    [("expense", "200"), ("income", "-200"), ("receivable", "-200")],
)
def test_the_sign_has_to_match_the_entry(
    client: TestClient, auth_headers: dict[str, str], account_id: int, kind: str, amount: str
) -> None:
    [entry] = create(client, auth_headers, kind=kind, person="Ana", expected_amount="200")[
        "entries"
    ]
    tx = transaction(client, auth_headers, account_id, amount)

    response = link(client, auth_headers, tx["id"], entry["id"])

    assert response.status_code == 422
    assert "despesa só pode ser paga por um gasto" in response.json()["detail"]


def test_a_receivable_can_be_paid_by_an_income(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [loan] = create(
        client,
        auth_headers,
        kind="receivable",
        person="Ana",
        description="Empréstimo",
        expected_amount="200",
    )["entries"]
    pix = transaction(client, auth_headers, account_id, "200", description="Pix da Ana")

    assert link(client, auth_headers, pix["id"], loan["id"]).status_code == 200
    data = summary(client, auth_headers, "2026-12")
    assert data["receivables"] == []  # recebido sai do "a receber"
    assert data["statement_income"] == "0.00"


def test_one_entry_is_paid_by_one_transaction(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, expected_amount="1500")["entries"]
    first = transaction(client, auth_headers, account_id, "-1500")
    second = transaction(client, auth_headers, account_id, "-1500")
    link(client, auth_headers, first["id"], rent["id"])

    response = link(client, auth_headers, second["id"], rent["id"])

    assert response.status_code == 409
    assert link(client, auth_headers, first["id"], rent["id"]).status_code == 200  # a mesma


def test_cannot_link_to_someone_elses_entry(
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
    account_id: int,
) -> None:
    [theirs] = create(client, other_headers, expected_amount="100")["entries"]
    tx = transaction(client, auth_headers, account_id, "-100")

    response = link(client, auth_headers, tx["id"], theirs["id"])

    assert response.status_code == 422
    assert summary(client, other_headers, "2026-12")["expenses"][0]["status"] == "pending"


def test_salary_deposit_does_not_count_twice(
    client: TestClient,
    auth_headers: dict[str, str],
    account_id: int,
    category_ids: dict[str, int],
) -> None:
    salary_category = category_ids["Salário"]
    deposit = {"description": "Salário empresa", "category_id": salary_category}
    transaction(client, auth_headers, account_id, "5000", **deposit)
    transaction(client, auth_headers, account_id, "5000", date="2026-11-05", **deposit)
    client.put(
        "/planning/salary",
        json={"amount": "5000", "effective_from": "2026-12"},
        headers=auth_headers,
    )

    data = summary(client, auth_headers, "2026-12")

    assert data["salary"] == "5000.00"
    assert data["statement_income"] == "0.00"  # o salário fixo já conta o depósito
    assert data["total_income"] == "5000.00"
    # em novembro não havia salário fixo: o depósito do extrato é a renda do mês
    assert summary(client, auth_headers, "2026-11")["statement_income"] == "5000.00"


# ---------- sugestões de ligação ----------


def matches(client: TestClient, headers: dict[str, str]) -> Any:
    response = client.get("/planning/matches", params={"month": "2026-12"}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_suggests_the_statement_line_that_paid_each_bill(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, description="Aluguel", expected_amount="1800")["entries"]
    [power] = create(
        client, auth_headers, description="Energia", due_date="2026-12-15", expected_amount="180"
    )["entries"]
    [gym] = create(
        client, auth_headers, description="Academia", due_date="2026-12-05", expected_amount="99.90"
    )["entries"]
    boleto = transaction(
        client, auth_headers, account_id, "-1800", description="Pagamento de boleto - aluguel"
    )
    enel = transaction(  # valor diferente, mas a descrição bate
        client, auth_headers, account_id, "-212.40", description="Débito automático ENEL energia"
    )
    smart = transaction(  # descrição nada a ver, mas mesmo valor perto do vencimento
        client, auth_headers, account_id, "-99.90", date="2026-12-06", description="SMARTFIT"
    )
    transaction(client, auth_headers, account_id, "-1800", date="2026-12-28")  # outro igual
    transaction(client, auth_headers, account_id, "-35", description="Padaria")

    found = {
        (m["transaction_id"], m["entry_id"]): m["reason"] for m in matches(client, auth_headers)
    }

    assert found == {
        (boleto["id"], rent["id"]): "descrição parecida",
        (enel["id"], power["id"]): "descrição parecida",
        (smart["id"], gym["id"]): "mesmo valor e data próxima",
    }


def test_no_suggestion_when_far_apart_or_already_linked(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, description="Aluguel", expected_amount="1800")["entries"]
    create(client, auth_headers, description="Seguro", due_date="2026-12-01", expected_amount="90")
    create(client, auth_headers, kind="income", description="Freela", expected_amount="500")
    transaction(client, auth_headers, account_id, "-90", date="2026-12-28")  # longe da data
    transaction(client, auth_headers, account_id, "-500", description="Freela")  # sinal errado
    transaction(client, auth_headers, account_id, "-900", description="Aluguel")  # 50% de diferença
    paid = transaction(client, auth_headers, account_id, "-1800", description="Aluguel dez")
    link(client, auth_headers, paid["id"], rent["id"])

    assert matches(client, auth_headers) == []


def test_accepting_links_all_pairs(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, description="Aluguel", expected_amount="1800")["entries"]
    [loan] = create(client, auth_headers, kind="receivable", person="Ana", expected_amount="200")[
        "entries"
    ]
    boleto = transaction(client, auth_headers, account_id, "-1800", description="Aluguel")
    pix = transaction(client, auth_headers, account_id, "200", description="Pix Ana")
    pairs = [
        {"transaction_id": boleto["id"], "entry_id": rent["id"]},
        {"transaction_id": pix["id"], "entry_id": loan["id"]},
    ]

    response = client.post("/planning/matches", json={"pairs": pairs}, headers=auth_headers)

    assert response.json() == {"linked": 2}
    data = summary(client, auth_headers, "2026-12")
    assert (data["statement_count"], data["receivables"]) == (0, [])
    assert data["expenses"][0]["status"] == "paid"


def test_accepting_is_all_or_nothing(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    [rent] = create(client, auth_headers, expected_amount="1800")["entries"]
    boleto = transaction(client, auth_headers, account_id, "-1800")
    income = transaction(client, auth_headers, account_id, "1800")
    pairs = [
        {"transaction_id": boleto["id"], "entry_id": rent["id"]},
        {"transaction_id": income["id"], "entry_id": rent["id"]},  # sinal errado
    ]

    response = client.post("/planning/matches", json={"pairs": pairs}, headers=auth_headers)

    assert response.status_code == 422
    assert summary(client, auth_headers, "2026-12")["expenses"][0]["status"] == "pending"
    assert (
        client.get(f"/transactions/{boleto['id']}", headers=auth_headers).json()["planned_entry_id"]
        is None
    )


# ---------- lançado já pago, de uma conta ----------


def test_paid_entry_with_account_creates_the_linked_transaction(
    client: TestClient, auth_headers: dict[str, str], account_id: int, category_ids: dict[str, int]
) -> None:
    created = create(
        client,
        auth_headers,
        description="Notebook",
        status="paid",
        expected_amount="300",
        installment_total=3,
        category_id=category_ids["Compras"],
        account_id=account_id,
    )["entries"]

    [tx] = client.get("/transactions", headers=auth_headers).json()["items"]
    assert (tx["amount"], tx["date"], tx["description"]) == ("-300.00", "2026-12-10", "Notebook")
    assert (tx["planned_entry_id"], tx["category_id"]) == (
        created[0]["id"],
        category_ids["Compras"],
    )
    assert tx["categorized_by"] == "manual"
    data = summary(client, auth_headers, "2026-12")
    assert (data["expenses_total"], data["statement_count"]) == ("300.00", 0)  # uma vez só


def test_paid_income_with_account_is_a_positive_transaction(
    client: TestClient, auth_headers: dict[str, str], account_id: int
) -> None:
    create(
        client,
        auth_headers,
        kind="income",
        description="Freela site",
        status="paid",
        actual_amount="750",
        account_id=account_id,
    )

    [tx] = client.get("/transactions", headers=auth_headers).json()["items"]
    assert tx["amount"] == "750.00"
    assert summary(client, auth_headers, "2026-12")["total_income"] == "750.00"


def test_account_only_for_paid_and_only_yours(
    client: TestClient, auth_headers: dict[str, str], other_headers: dict[str, str], account_id: int
) -> None:
    body = {"kind": "expense", "due_date": "2026-12-10", "description": "X", "expected_amount": "5"}
    pending = client.post(
        "/planning/entries", json={**body, "account_id": account_id}, headers=auth_headers
    )
    theirs = client.post(
        "/planning/entries",
        json={**body, "status": "paid", "account_id": account_id},
        headers=other_headers,
    )

    assert pending.status_code == 422
    assert "só vale para o que já foi pago" in pending.text
    assert theirs.status_code == 422
    assert summary(client, other_headers, "2026-12")["expenses"] == []  # nada pela metade
