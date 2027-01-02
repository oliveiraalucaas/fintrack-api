import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import pyarrow as pa
import pytest

FRONTEND = Path(__file__).parent.parent
sys.path.insert(0, str(FRONTEND))

import api_client  # noqa: E402

APP = str(FRONTEND / "app.py")

ROUTES: dict[tuple[str, str], Any] = {
    ("POST", "/auth/login"): {"access_token": "token-falso", "token_type": "bearer"},
    ("GET", "/users/me"): {"id": 1, "email": "demo@fintrack.dev", "full_name": "Usuária Demo"},
    ("GET", "/users/me/dashboard"): {
        "cards": ["categories", "monthly", "budgets", "top_expenses"],
        "metrics": ["income", "expenses", "net", "savings_rate"],
        "customized": False,
    },
    ("GET", "/users/me/notifications"): {
        "email": "ana@example.com",
        "email_enabled": False,
        "days_ahead": 3,
        "can_receive": True,
        "sending_configured": True,
    },
    ("GET", "/workspaces"): [
        {
            "id": 1,
            "name": "Pessoal",
            "role": "owner",
            "is_default": True,
            "created_at": "2026-12-01T10:00:00Z",
        }
    ],
    ("GET", "/accounts"): [
        {"id": 1, "name": "Conta Nubank", "type": "checking", "balance": "10.00"}
    ],
    ("GET", "/categories"): [{"id": 1, "name": "Mercado", "kind": "expense"}],
    ("GET", "/reports/summary"): {
        "income": "7232.97",
        "expenses": "2496.17",
        "net": "4736.80",
        "savings_rate": 65.5,
        "transaction_count": 27,
        "average_daily_expense": "118.87",
    },
    ("GET", "/reports/by-category"): {
        "total": "100.00",
        "categories": [
            {
                "category_id": 1,
                "category_name": "Mercado",
                "total": "100.00",
                "count": 1,
                "percentage": 100.0,
            }
        ],
    },
    ("GET", "/reports/monthly"): {
        "months": [
            {"month": "2026-12", "income": "7232.97", "expenses": "2496.17", "net": "4736.80"}
        ]
    },
    ("GET", "/budgets"): [{"id": 7, "category_id": 1, "monthly_limit": "500.00"}],
    ("GET", "/budgets/status"): {
        "budgets": [
            {
                "budget_id": 7,
                "category_id": 1,
                "category_name": "Mercado",
                "spent": "550.25",
                "monthly_limit": "500.00",
                "percentage_used": 110.1,
                "status": "exceeded",
            }
        ]
    },
    ("GET", "/reports/top-expenses"): {
        "items": [
            {
                "date": "2026-12-05",
                "description": "Aluguel",
                "amount": "-1800.00",
                "category_name": "Moradia",
            }
        ]
    },
    ("GET", "/transactions"): {
        "items": [
            {
                "id": 1,
                "date": "2026-12-05",
                "description": "SUPERMERCADO",
                "category_id": 1,
                "categorized_by": "rule",
                "account_id": 1,
                "amount": "-100.00",
            }
        ],
        "total": 1,
    },
    ("GET", "/imports"): [],
    ("GET", "/planning/matches"): [],
    ("GET", "/transactions/transfers/suggestions"): [],
    ("GET", "/transactions/transfers/bill-warnings"): [],
    ("GET", "/planning/imports"): [],
    ("GET", "/rules/suggestions"): [
        {
            "pattern": "petz",
            "match_type": "word",
            "category_id": 1,
            "category_name": "Pets",
            "occurrences": 3,
            "examples": ["PETZ LOJA 12"],
        }
    ],
    ("GET", "/planning/summary"): {
        "month": "2026-12",
        "available_months": ["2026-11", "2026-12", "2027-01"],
        "salary": "7200.00",
        "extra_income": "900.00",
        "statement_income": "0.00",
        "statement_expenses": "0.00",
        "statement_count": 0,
        "total_income": "8100.00",
        "receivables_total": "750.00",
        "total_with_receivables": "8850.00",
        "expenses_total": "3500.00",
        "expenses_expected": "3516.58",
        "expenses_pending": "925.30",
        "current_balance": "4600.00",
        "forecast_surplus": "5333.42",
        "committed_percentage": 39.7,
        "expenses": [
            {
                "id": 10,
                "kind": "expense",
                "status": "paid",
                "due_date": "2026-12-05",
                "description": "Aluguel",
                "person": None,
                "installment_label": None,
                "expected_amount": "1800.00",
                "actual_amount": "1800.00",
            },
            {
                "id": 11,
                "kind": "expense",
                "status": "pending",
                "due_date": "2026-12-25",
                "description": "Notebook",
                "person": "Eu",
                "installment_label": "4/12",
                "expected_amount": "416.50",
                "actual_amount": None,
            },
        ],
        "receivables": [
            {
                "id": 20,
                "kind": "receivable",
                "status": "pending",
                "due_date": "2026-12-10",
                "description": "Empréstimo",
                "person": "Bruno",
                "installment_label": "2/4",
                "expected_amount": "250.00",
                "actual_amount": None,
            }
        ],
        "receivables_by_person": [{"person": "Bruno", "total": "250.00"}],
        "balance_evolution": [
            {"month": "2026-11", "balance": "-120.00"},
            {"month": "2026-12", "balance": "4600.00"},
        ],
    },
    # todos os lançamentos do mês (os do resumo, mais uma entrada), com os campos completos
    ("GET", "/planning/entries"): [
        {
            "id": 10,
            "kind": "expense",
            "status": "paid",
            "due_date": "2026-12-05",
            "description": "Aluguel",
            "person": None,
            "category_id": None,
            "series_id": None,
            "installment_number": 1,
            "installment_total": 1,
            "installment_label": None,
            "expected_amount": "1800.00",
            "actual_amount": "1800.00",
            "notes": None,
        },
        {
            "id": 11,
            "kind": "expense",
            "status": "pending",
            "due_date": "2026-12-25",
            "description": "Notebook",
            "person": "Eu",
            "category_id": 1,
            "series_id": "serie-notebook",
            "installment_number": 4,
            "installment_total": 12,
            "installment_label": "4/12",
            "expected_amount": "416.50",
            "actual_amount": None,
            "notes": None,
        },
        {
            "id": 15,
            "kind": "income",
            "status": "paid",
            "due_date": "2026-12-15",
            "description": "Freela",
            "person": None,
            "category_id": None,
            "series_id": None,
            "installment_number": 1,
            "installment_total": 1,
            "installment_label": None,
            "expected_amount": "900.00",
            "actual_amount": "900.00",
            "notes": None,
        },
        {
            "id": 20,
            "kind": "receivable",
            "status": "pending",
            "due_date": "2026-12-10",
            "description": "Empréstimo",
            "person": "Bruno",
            "category_id": None,
            "series_id": "serie-emprestimo",
            "installment_number": 2,
            "installment_total": 4,
            "installment_label": "2/4",
            "expected_amount": "250.00",
            "actual_amount": None,
            "notes": None,
        },
    ],
    ("GET", "/planning/salary"): {
        "month": "2026-12",
        "current": {"amount": "7200.00", "pay_day": 5, "effective_from": "2026-06"},
        "history": [{"amount": "7200.00", "pay_day": 5, "effective_from": "2026-06"}],
    },
    ("GET", "/rules"): [{"pattern": "uber", "match_type": "word", "category_id": 1, "priority": 0}],
    ("GET", "/workspaces/1/members"): [
        {
            "user_id": 1,
            "full_name": "Usuária Demo",
            "email": "demo@fintrack.dev",
            "role": "owner",
            "joined_at": "2026-12-01T10:00:00Z",
        }
    ],
    ("GET", "/workspaces/1/invites"): [],
}


class FakeApi:
    def __init__(self) -> None:
        self.routes = dict(ROUTES)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def __call__(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        path = url.split("://", 1)[1].split("/", 1)[1]
        path = "/" + path
        self.calls.append((method, path, kwargs))
        body = self.routes.get((method, path))
        if callable(body):  # resposta que depende do pedido (ex.: prévia ou gravação)
            body = body(**kwargs)
        if isinstance(body, httpx.Response):
            return body
        if body is None:
            return httpx.Response(404, json={"detail": f"rota falsa ausente: {method} {path}"})
        return httpx.Response(200, json=body)


@pytest.fixture
def fake_api(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    fake = FakeApi()
    monkeypatch.setattr(api_client.httpx, "request", fake)
    return fake


@pytest.fixture
def logged_in() -> Callable[[Any], Any]:
    def _login(app: Any) -> Any:
        app.session_state["token"] = "token-falso"
        app.session_state["user"] = ROUTES[("GET", "/users/me")]
        app.session_state["help_seen"] = True  # o "Como usar" automático tem testes próprios
        return app

    return _login


def echarts(app: Any) -> list[tuple[dict[str, Any], pd.DataFrame | None, str]]:
    """Cada gráfico ECharts da tela: (opções, tabela do dataset ou None, texto alternativo)."""
    import json

    found = []
    for chart in app.get("echarts_chart"):
        spec = json.loads(chart.proto.spec)
        frames = {
            d.name: pa.ipc.open_stream(d.data.data).read_pandas() for d in chart.proto.datasets
        }
        source = spec.get("dataset", {}).get("source", {}).get("name")
        found.append((spec, frames.get(source), chart.proto.alt))
    return found


def open_add(app: Any, choice: str | None = None) -> Any:
    """Clica em "Adicionar" (o botão do topo da página) e escolhe o que registrar."""
    app = next(b for b in app.button if b.label == "Adicionar").click().run(timeout=30)
    if choice is not None:
        picker = next(g for g in app.button_group if g.label == "O que você quer registrar?")
        app = picker.set_value(choice).run(timeout=30)
    return app
