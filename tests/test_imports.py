from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.services import imports

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def upload(client: TestClient, auth_headers: dict[str, str], account_id: int):  # type: ignore[no-untyped-def]
    def _upload(
        filename: str,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        **form: Any,
    ):  # type: ignore[no-untyped-def]
        data = {"account_id": str(account_id), **{k: str(v) for k, v in form.items()}}
        body = content if content is not None else (FIXTURES / filename).read_bytes()
        return client.post(
            "/imports",
            files={"file": (filename, body)},
            data=data,
            headers=headers or auth_headers,
        )

    return _upload


def _transactions(client: TestClient, headers: dict[str, str]) -> list[dict[str, Any]]:
    return list(client.get("/transactions", headers=headers).json()["items"])


def test_import_nubank_account(upload, client: TestClient, auth_headers: dict[str, str]) -> None:  # type: ignore[no-untyped-def]
    response = upload("nubank_conta.csv")

    assert response.status_code == 201
    body = response.json()
    assert body["format"] == "nubank_account_csv"
    assert body["filename"] == "nubank_conta.csv"
    assert (body["total_rows"], body["imported_count"], body["duplicate_count"]) == (5, 5, 0)
    assert body["errors"] == []

    txs = _transactions(client, auth_headers)
    assert len(txs) == 5
    assert all(t["import_id"] == body["id"] for t in txs)
    assert {t["amount"] for t in txs} >= {"5000.00", "-58.90"}


def test_reimporting_same_file_does_not_duplicate(
    upload,
    client: TestClient,
    auth_headers: dict[str, str],  # type: ignore[no-untyped-def]
) -> None:
    upload("nubank_cartao.csv")

    second = upload("nubank_cartao.csv").json()

    assert (second["imported_count"], second["duplicate_count"]) == (0, 5)
    assert len(_transactions(client, auth_headers)) == 5


def test_identical_rows_in_same_file_are_kept(
    upload,
    client: TestClient,
    auth_headers: dict[str, str],  # type: ignore[no-untyped-def]
) -> None:
    """Duas compras iguais na mesma padaria, no mesmo dia, são duas transações."""
    upload("nubank_cartao.csv")

    padaria = [t for t in _transactions(client, auth_headers) if "Padaria" in t["description"]]

    assert len(padaria) == 2


def test_overlapping_statement_imports_only_new_rows(upload) -> None:  # type: ignore[no-untyped-def]
    upload("x.csv", b"data,descricao,valor\n01/11/2026,Cafe,-5\n02/11/2026,Pao,-3\n")

    result = upload(
        "y.csv", b"data,descricao,valor\n02/11/2026,PAO,-3.00\n03/11/2026,Leite,-6\n"
    ).json()

    assert (result["imported_count"], result["duplicate_count"]) == (1, 1)


def test_repeated_external_id_inside_file_is_duplicate(upload) -> None:  # type: ignore[no-untyped-def]
    content = (
        b"Data,Valor,Identificador,Descri\xc3\xa7\xc3\xa3o\n"
        b"01/11/2026,-5.00,abc,Cafe\n"
        b"01/11/2026,-5.00,abc,Cafe\n"
    )

    result = upload("x.csv", content).json()

    assert (result["imported_count"], result["duplicate_count"]) == (1, 1)


def test_same_file_in_other_account_is_imported(
    upload,
    client: TestClient,
    auth_headers: dict[str, str],  # type: ignore[no-untyped-def]
) -> None:
    upload("extrato.ofx")
    other = client.post("/accounts", json={"name": "Inter"}, headers=auth_headers).json()

    result = upload("extrato.ofx", account_id=other["id"]).json()

    assert result["imported_count"] == 3


def test_import_reports_row_errors(upload) -> None:  # type: ignore[no-untyped-def]
    result = upload("generico_latin1.csv").json()

    assert result["format"] == "generic_csv"
    assert (result["total_rows"], result["imported_count"], result["error_count"]) == (5, 3, 2)
    assert [e["line"] for e in result["errors"]] == [5, 6]


def test_explicit_format_overrides_detection(upload) -> None:  # type: ignore[no-untyped-def]
    response = upload("nubank_conta.csv", format="ofx")

    assert response.status_code == 422
    assert "OFX" in response.json()["detail"]


def test_invalid_format_value_returns_422(upload) -> None:  # type: ignore[no-untyped-def]
    assert upload("nubank_conta.csv", format="xlsx").status_code == 422


def test_unrecognized_file_returns_422(upload) -> None:  # type: ignore[no-untyped-def]
    response = upload("x.csv", b"foo,bar\n1,2\n")

    assert response.status_code == 422
    assert "não encontrada" in response.json()["detail"]


def test_too_large_file_returns_413(upload, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(imports, "MAX_FILE_BYTES", 100)

    response = upload("nubank_conta.csv")

    assert response.status_code == 413


def test_too_many_rows_returns_422(upload, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(imports, "MAX_ROWS", 2)

    response = upload("nubank_conta.csv")

    assert response.status_code == 422


def test_cannot_import_into_other_users_account(
    upload,
    other_headers: dict[str, str],  # type: ignore[no-untyped-def]
) -> None:
    response = upload("nubank_conta.csv", headers=other_headers)

    assert response.status_code == 422


def test_import_requires_auth(client: TestClient, account_id: int) -> None:
    response = client.post(
        "/imports", files={"file": ("x.csv", b"a")}, data={"account_id": str(account_id)}
    )

    assert response.status_code == 401


def test_list_and_undo_import(
    upload,
    client: TestClient,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],  # type: ignore[no-untyped-def]
) -> None:
    first = upload("nubank_conta.csv").json()
    second = upload("extrato.ofx").json()

    history = client.get("/imports", headers=auth_headers).json()
    assert [i["id"] for i in history] == [second["id"], first["id"]]
    assert client.get("/imports", headers=other_headers).json() == []
    assert client.delete(f"/imports/{first['id']}", headers=other_headers).status_code == 404

    undo = client.delete(f"/imports/{first['id']}", headers=auth_headers)

    assert undo.status_code == 200
    assert undo.json() == {"deleted_transactions": 5}
    assert len(_transactions(client, auth_headers)) == 3
    assert client.delete(f"/imports/{first['id']}", headers=auth_headers).status_code == 404


def test_undo_allows_reimport(upload, client: TestClient, auth_headers: dict[str, str]) -> None:  # type: ignore[no-untyped-def]
    first = upload("extrato.ofx").json()
    client.delete(f"/imports/{first['id']}", headers=auth_headers)

    again = upload("extrato.ofx").json()

    assert again["imported_count"] == 3
