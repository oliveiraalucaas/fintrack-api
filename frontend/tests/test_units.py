from decimal import Decimal

import api_client
import httpx
import pandas as pd
import pytest
from api_client import ApiError, FinTrackClient
from formatting import brl, percent


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1234.5", "R$ 1.234,50"), (Decimal("-0.5"), "-R$ 0,50"), (1000000, "R$ 1.000.000,00")],
)
def test_brl(value: object, expected: str) -> None:
    assert brl(value) == expected  # type: ignore[arg-type]


def test_percent() -> None:
    assert percent(57.83) == "57,8%"
    assert percent(None) == "-"


def test_connection_error_becomes_api_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object, **__: object) -> httpx.Response:
        raise httpx.ConnectError("recusada")

    monkeypatch.setattr(api_client.httpx, "request", boom)

    with pytest.raises(ApiError) as error:
        FinTrackClient().get("/health")
    assert error.value.status_code == 0
    assert "não foi possível falar com a API" in error.value.detail


def test_non_json_error_uses_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        api_client.httpx, "request", lambda *a, **k: httpx.Response(502, text="Bad Gateway")
    )

    with pytest.raises(ApiError, match="Bad Gateway"):
        FinTrackClient().get("/health")


def test_token_and_url(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake(method: str, url: str, **kwargs: object) -> httpx.Response:
        seen.update(url=url, headers=kwargs["headers"], params=kwargs["params"])
        return httpx.Response(200, json=[])

    monkeypatch.setenv("FINTRACK_API_URL", "http://localhost:8000/")
    monkeypatch.setattr(api_client.httpx, "request", fake)

    FinTrackClient(token="abc").get("/accounts", account_id=None, limit=5)

    assert seen == {
        "url": "http://localhost:8000/accounts",
        "headers": {"Authorization": "Bearer abc"},
        "params": {"limit": 5},
    }


def test_brl_whole_rounds_to_reais() -> None:
    from formatting import brl_whole

    assert brl_whole("908.08") == "R$ 908"
    assert brl_whole("1800.50") == "R$ 1.800"  # meio arredonda para o par, como o Decimal
    assert brl_whole("12345.67") == "R$ 12.346"
    assert brl_whole("-25.00") == "-R$ 25"


def test_category_bars_sorts_biggest_first() -> None:
    import charts

    frame = pd.DataFrame(
        {"categoria": ["A", "B"], "total": [10.0, 30.0], "valor": ["x", "y"], "parte": ["", ""]}
    )
    option = charts.category_bars(frame)
    assert list(option["dataset"]["source"]["categoria"]) == ["B", "A"]
    assert option["series"][0]["label"]["formatter"] == "{@valor}"


def test_budget_bars_colors_by_level_and_scale_shows_overflow() -> None:
    import charts

    frame = pd.DataFrame(
        {
            "categoria": ["Mercado", "Lazer"],
            "uso": [130.0, 20.0],
            "nivel": [charts.BUDGET_LEVEL["exceeded"], charts.BUDGET_LEVEL["ok"]],
            "rotulo": ["", ""],
            "detalhe": ["", ""],
        }
    )
    option = charts.budget_bars(frame, "#0a0", "#fa0", "#d00")
    assert option["xAxis"]["max"] == 130.0  # a barra estourada não é cortada em 100%
    colors = [d["itemStyle"]["color"] for d in option["series"][0]["data"]]
    assert colors == ["#d00", "#0a0"]


def test_balance_line_pieces_are_closed() -> None:
    """Faixa aberta dos dois lados quebra o gradiente da linha no ECharts ("coord")."""
    import charts

    frame = pd.DataFrame({"mes": ["jan/26"], "saldo": [-5.0], "saldo_txt": ["-R$ 5,00"]})
    pieces = charts.balance_line(frame, "#0a0", "#d00")["visualMap"]["pieces"]
    assert {"lt": 0, "color": "#d00"} in pieces
    assert any("gte" in p and "lte" in p for p in pieces)


def test_month_options_cover_two_years_back_and_one_ahead() -> None:
    import datetime as dt

    from formatting import month_options

    months = month_options(dt.date(2026, 12, 26))
    assert months[0] == "2025-01" and months[-1] == "2027-12"
    assert "2026-12" in months and months == sorted(months)


@pytest.mark.parametrize(
    ("month", "expected"),
    [
        ("2026-02", ("2026-02-01", "2026-02-28")),
        ("2026-12", ("2026-12-01", "2026-12-26")),  # mês corrente: até hoje
        ("2027-01", ("2027-01-01", "2027-01-31")),
    ],
)
def test_month_range(month: str, expected: tuple[str, str]) -> None:
    import datetime as dt

    from formatting import month_range

    first, last = month_range(month, dt.date(2026, 12, 26))
    assert (str(first), str(last)) == expected


def test_period_text() -> None:
    import datetime as dt

    from formatting import period_text

    assert period_text(dt.date(2026, 12, 1), dt.date(2026, 12, 26)) == "01/12 a 26/12/2026"
    assert period_text(dt.date(2025, 12, 1), dt.date(2026, 1, 5)) == "01/12/2025 a 05/01/2026"


def test_status_changes_keeps_the_new_choice() -> None:
    from formatting import status_changes

    before = [["Pendente"], ["Pago"], ["Pendente"]]
    after = [["Pendente", "Pago"], [], ["Pendente"]]  # escolheu Pago; esvaziou; nada
    assert status_changes(before, after) == {0: "Pago"}


def test_selected_index_reads_the_clicked_bar() -> None:
    import charts

    assert charts.selected_index(None) is None
    assert charts.selected_index({"selection": {"selected": []}}) is None
    event = {"selection": {"selected": [{"series_index": 0, "data_indices": [2]}]}}
    assert charts.selected_index(event) == 2


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (-3, "Atrasada desde 23/12"),
        (0, "Vence hoje"),
        (1, "Vence amanhã"),
        (4, "Vence em 4 dias (30/12)"),
    ],
)
def test_due_text(days: int, expected: str) -> None:
    import datetime as dt

    from formatting import due_text

    today = dt.date(2026, 12, 26)
    assert due_text(today + dt.timedelta(days=days), today) == expected


def test_bills_due_keeps_pending_within_the_week_most_urgent_first() -> None:
    import datetime as dt

    from formatting import bills_due

    entries: list[dict[str, object]] = [
        {"id": 1, "status": "pending", "due_date": "2026-12-30"},
        {"id": 2, "status": "pending", "due_date": "2026-12-20"},  # atrasada
        {"id": 3, "status": "paid", "due_date": "2026-12-27"},
        {"id": 4, "status": "pending", "due_date": "2027-01-10"},  # longe demais
    ]
    due = bills_due(entries, dt.date(2026, 12, 26))
    assert [e["id"] for e in due] == [2, 1]
