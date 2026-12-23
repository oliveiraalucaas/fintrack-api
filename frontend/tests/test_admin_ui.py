"""Página da administração do sistema: só existe para quem administra, e mostra os totais."""

from collections.abc import Callable

from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from tests.conftest import APP, FakeApi
from tests.test_app import run
from tests.test_workspaces_ui import BIA

STATS = {
    "users": 1234,
    "new_users_30d": 12,
    "workspaces": 1300,
    "shared_workspaces": 40,
    "planned_entries": 56789,
    "transactions": 98765,
    "planning_imports": 7,
    "statement_imports": 30,
}


def open_admin(app: AppTest) -> AppTest:
    """Abre /admin como um link direto (para quem não administra, ela nem está no menu)."""
    app._page_hash = calc_hash("admin")
    return run(app)


def stats_calls(fake_api: FakeApi) -> int:
    return len([c for c in fake_api.calls if c[1] == "/admin/stats"])


def test_admin_sees_the_system_totals(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/admin/stats")] = STATS
    app = run(logged_in(AppTest.from_file(APP)))
    app.session_state["user"] = {**BIA, "is_admin": True}

    app = open_admin(app)

    assert app.header[0].value == "Administração do sistema"
    assert {m.label: m.value for m in app.metric} == {
        "Contas": "1.234",
        "Contas novas": "12",
        "Workspaces": "1.300",
        "Compartilhados": "40",
        "Lançamentos": "56.789",
        "Transações": "98.765",
        "Planilhas importadas": "7",
        "Extratos importados": "30",
    }
    assert any("sem contar a demo pública" in c.value for c in app.caption)


def test_only_admins_get_the_page(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/admin/stats")] = STATS
    app = run(logged_in(AppTest.from_file(APP)))
    app.session_state["user"] = {**BIA, "is_admin": False}

    app = open_admin(app)

    assert app.header[0].value != "Administração do sistema"
    assert stats_calls(fake_api) == 0


def test_admin_link_asks_to_log_in_first(fake_api: FakeApi) -> None:
    """Deslogado, /admin mostra o login (como as outras páginas), sem pedir os totais."""
    app = open_admin(run(AppTest.from_file(APP)))

    assert [b.label for b in app.button if b.label == "Entrar"]
    assert stats_calls(fake_api) == 0
