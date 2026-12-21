import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

FRONTEND = Path(__file__).parent.parent
sys.path.insert(0, str(FRONTEND))

import api_client  # noqa: E402

APP = str(FRONTEND / "app.py")

ROUTES: dict[tuple[str, str], Any] = {
    ("POST", "/auth/login"): {"access_token": "token-falso", "token_type": "bearer"},
    ("GET", "/users/me"): {"id": 1, "email": "demo@fintrack.dev", "full_name": "Usuária Demo"},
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
    ("GET", "/budgets/status"): {
        "budgets": [
            {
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
    ("GET", "/rules"): [{"pattern": "uber", "match_type": "word", "category_id": 1, "priority": 0}],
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
        return app

    return _login
