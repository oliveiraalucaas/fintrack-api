"""Interface dos workspaces: seletor, modo leitura, membros, convites e "lançado por"."""

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import APP, FakeApi
from tests.test_app import open_page, run

PESSOAL = {
    "id": 1,
    "name": "Pessoal",
    "role": "owner",
    "is_default": True,
    "created_at": "2026-12-01T10:00:00Z",
}
CASA = {
    "id": 2,
    "name": "Casa",
    "role": "editor",
    "is_default": False,
    "created_at": "2026-12-02T10:00:00Z",
}


BIA = {"id": 1, "email": "bia@example.com", "full_name": "Bia Rocha"}


def as_member(app: AppTest) -> AppTest:
    """Uma conta comum: a conta demo, pública, não gerencia membros nem workspaces."""
    app.session_state["user"] = BIA
    return app


def workspace_header(fake_api: FakeApi, path: str) -> str | None:
    """X-Workspace-Id da última chamada à rota."""
    call = [c for c in fake_api.calls if c[1] == path][-1]
    headers: dict[str, str] = call[2]["headers"]
    return headers.get("X-Workspace-Id")


def test_picker_sends_the_chosen_workspace(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/workspaces")] = [PESSOAL, CASA]
    app = run(logged_in(AppTest.from_file(APP)))

    picker = app.sidebar.selectbox(key="workspace_id")
    assert picker.value == 1  # abre no workspace padrão
    assert picker.options == ["Pessoal · dono", "Casa · editor"]
    assert workspace_header(fake_api, "/reports/summary") == "1"

    run(picker.set_value(2))

    assert workspace_header(fake_api, "/reports/summary") == "2"
    assert app.session_state["workspace_id"] == 2


def test_viewer_gets_read_only_pages(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": "viewer", "is_default": True}]
    app = run(logged_in(AppTest.from_file(APP)))
    assert any("pode consultar tudo" in c.value for c in app.caption)

    open_page(app, "Planejamento")
    # os botões de formulário (st.form_submit_button) também aparecem em app.button
    labels = [b.label for b in app.button]
    assert not {"Salvar", "Confirmar", "Marcar como recebido"} & set(labels)
    assert not [n for n in app.number_input if n.label == "Valor do salário"]

    open_page(app, "Importar extrato")
    assert not [b for b in app.button if b.label.startswith("Desfazer")]
    assert not app.get("file_uploader")

    open_page(app, "Regras")
    assert not [b for b in app.button if b.label == "Criar regra e recategorizar"]


def test_editor_sees_the_forms(fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]) -> None:
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "is_default": True}]
    app = run(logged_in(AppTest.from_file(APP)))
    assert not any("pode consultar tudo" in c.value for c in app.caption)

    open_page(app, "Planejamento")

    assert [n for n in app.number_input if n.label == "Valor do salário"]


def members_routes(fake_api: FakeApi, role: str) -> None:
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": role, "is_default": True}]
    fake_api.routes[("GET", "/workspaces/2/members")] = [
        {
            "user_id": 7,
            "full_name": "Ana Souza",
            "email": "ana@example.com",
            "role": "owner",
            "joined_at": "2026-12-01T10:00:00Z",
        },
        {
            "user_id": 1,
            "full_name": "Bia Rocha",
            "email": "bia@example.com",
            "role": role,
            "joined_at": "2026-12-02T10:00:00Z",
        },
        {
            "user_id": 9,
            "full_name": "Carla Dias",
            "email": "carla@example.com",
            "role": "viewer",
            "joined_at": "2026-12-03T10:00:00Z",
        },
    ]
    fake_api.routes[("GET", "/workspaces/2/invites")] = []


def test_admin_invites_and_gets_a_link(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    members_routes(fake_api, "admin")
    fake_api.routes[("POST", "/workspaces/2/invites")] = {
        "id": 5,
        "email": "bruno@example.com",
        "role": "editor",
        "invited_by_name": "Bia Rocha",
        "expires_at": "2026-12-29T10:00:00Z",
        "created_at": "2026-12-22T10:00:00Z",
        "token": "tok-123",
    }
    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Membros")
    assert [r for r in app.dataframe[0].value["Nome"]] == [
        "Ana Souza",
        "Bia Rocha",
        "Carla Dias",
    ]
    role_box = next(s for s in app.selectbox if s.label == "Papel")
    assert role_box.options == ["Editor: lança e edita", "Leitor: só consulta"]  # abaixo de admin

    next(t for t in app.text_input if t.label == "E-mail da pessoa").input("bruno@example.com")
    run(next(b for b in app.button if b.label == "Enviar convite").click())

    sent = [c for c in fake_api.calls if c[0] == "POST" and c[1] == "/workspaces/2/invites"][-1]
    assert sent[2]["json"] == {"email": "bruno@example.com", "role": "editor"}
    assert app.code[0].value == "https://lom-fintrack-api.streamlit.app/?convite=tok-123"
    # só dá para mexer em quem está abaixo (a leitora Carla), não na dona
    member_box = next(s for s in app.selectbox if s.label == "Membro")
    assert member_box.options == ["Carla Dias (leitor)"]


@pytest.mark.parametrize(
    ("sent", "note", "message"),
    [
        (True, None, "Convite enviado por e-mail para **bruno@example.com**"),
        (False, "o envio de e-mail está em modo de teste", "Mande este link"),
    ],
)
def test_invite_says_whether_it_went_by_email(
    fake_api: FakeApi,
    logged_in: Callable[[AppTest], AppTest],
    sent: bool,
    note: str | None,
    message: str,
) -> None:
    members_routes(fake_api, "admin")
    fake_api.routes[("POST", "/workspaces/2/invites")] = {
        "id": 5,
        "email": "bruno@example.com",
        "role": "editor",
        "invited_by_name": "Bia Rocha",
        "expires_at": "2026-12-29T10:00:00Z",
        "created_at": "2026-12-22T10:00:00Z",
        "token": "tok-123",
        "email_sent": sent,
        "email_note": note,
    }
    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Membros")
    next(t for t in app.text_input if t.label == "E-mail da pessoa").input("bruno@example.com")
    run(next(b for b in app.button if b.label == "Enviar convite").click())

    assert any(message in s.value for s in app.success)
    captions = " ".join(c.value for c in app.caption)
    assert (note in captions) if note else ("Não foi por e-mail" not in captions)
    assert app.code[0].value == "https://lom-fintrack-api.streamlit.app/?convite=tok-123"


def test_editor_has_no_admin_tools_but_can_leave(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    members_routes(fake_api, "editor")
    fake_api.routes[("DELETE", "/workspaces/2/members/1")] = httpx.Response(204)
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "is_default": True}, PESSOAL]
    app = open_page(run(as_member(logged_in(AppTest.from_file(APP)))), "Membros")

    assert not [t for t in app.text_input if t.label == "E-mail da pessoa"]
    assert not [s for s in app.selectbox if s.label == "Membro"]
    run(next(b for b in app.button if b.label == "Sair deste workspace").click())

    assert ("DELETE", "/workspaces/2/members/1") in [(c[0], c[1]) for c in fake_api.calls]
    assert any("Você saiu do workspace Casa" in s.value for s in app.success)


def test_invite_link_is_accepted_after_login(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/invites/preview")] = {
        "workspace_name": "Casa",
        "role": "editor",
        "invited_by_name": "Ana Souza",
        "email": "bia@example.com",
        "expires_at": "2026-12-29T10:00:00Z",
    }
    fake_api.routes[("POST", "/invites/accept")] = CASA
    app = as_member(logged_in(AppTest.from_file(APP)))
    app.query_params["convite"] = "tok-abc"
    run(app)
    assert any("Ana Souza" in m.value and "Casa" in m.value for m in app.markdown)

    fake_api.routes[("GET", "/workspaces")] = [PESSOAL, CASA]
    run(next(b for b in app.button if b.label == "Aceitar convite").click())

    accepted = [c for c in fake_api.calls if c[1] == "/invites/accept"][-1]
    assert accepted[2]["json"] == {"token": "tok-abc"}
    assert app.session_state["workspace_id"] == 2  # já abre no workspace novo
    assert any("Você entrou no workspace Casa" in s.value for s in app.success)
    assert "invite_token" not in app.session_state


def test_invite_for_another_email_shows_the_reason(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("POST", "/invites/preview")] = httpx.Response(
        403, json={"detail": "este convite foi enviado para outro e-mail"}
    )
    app = logged_in(AppTest.from_file(APP))
    app.query_params["convite"] = "tok-abc"
    run(app)

    assert any("outro e-mail" in e.value for e in app.error)
    run(next(b for b in app.button if b.label == "Fechar aviso do convite").click())
    assert "invite_token" not in app.session_state


def test_invite_link_while_logged_out_explains_what_to_do(fake_api: FakeApi) -> None:
    app = AppTest.from_file(APP)
    app.query_params["convite"] = "tok-abc"
    run(app)

    assert any("convite" in i.value for i in app.info)
    assert app.session_state["invite_token"] == "tok-abc"


def shared_summary(fake_api: FakeApi) -> dict[str, Any]:
    summary: dict[str, Any] = dict(fake_api.routes[("GET", "/planning/summary")])
    expenses = [dict(e) for e in summary["expenses"]]
    expenses[0]["created_by_name"] = "Usuária Demo"
    expenses[1]["created_by_name"] = "Bruno Costa"
    summary["expenses"] = expenses
    summary["salary_by_member"] = [
        {"user_id": 1, "full_name": "Usuária Demo", "amount": "5000.00", "pay_day": 5},
        {"user_id": 2, "full_name": "Bruno Costa", "amount": "2200.00", "pay_day": 5},
    ]
    return summary


def test_shared_planning_shows_author_and_each_salary(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/planning/summary")] = shared_summary(fake_api)
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Planejamento")

    expenses = app.dataframe[0].value
    assert list(expenses["Lançado por"]) == ["Usuária Demo", "Bruno Costa"]
    income = next(m for m in app.metric if m.label == "Entradas do mês")
    assert "Usuária Demo R$ 5.000,00 + Bruno Costa R$ 2.200,00" in income.proto.help


def test_single_author_hides_the_column(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Planejamento")

    assert "Lançado por" not in app.dataframe[0].value.columns


def test_changing_page_reloads_roles(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    """Se outra pessoa mudou o seu papel, a próxima página já mostra o papel novo."""
    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "is_default": True}]
    app = run(logged_in(AppTest.from_file(APP)))
    assert not any("pode consultar tudo" in c.value for c in app.caption)

    fake_api.routes[("GET", "/workspaces")] = [{**CASA, "role": "viewer", "is_default": True}]
    open_page(app, "Planejamento")

    assert any("pode consultar tudo" in c.value for c in app.caption)


# --- conta demo ------------------------------------------------------------------------


def test_demo_sees_members_but_cannot_manage(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    members_routes(fake_api, "owner")  # nem como dona a demo gerencia
    fake_api.routes[("GET", "/workspaces/2/members")][1]["email"] = "demo@fintrack.dev"
    app = open_page(run(logged_in(AppTest.from_file(APP))), "Membros")

    assert len(app.dataframe[0].value) == 3  # vê quem participa
    assert any("conta demo é pública" in i.value for i in app.info)
    labels = {b.label for b in app.button}
    assert not labels & {"Enviar convite", "Mudar papel", "Renomear", "Criar workspace"}
    assert not labels & {"Sair deste workspace", "Excluir workspace", "Passar a posse"}
    assert not labels & {"Abrir este workspace ao entrar"}


def test_demo_login_points_to_the_shared_workspace(fake_api: FakeApi) -> None:
    fake_api.routes[("GET", "/workspaces")] = [PESSOAL, CASA]
    app = run(AppTest.from_file(APP))

    run(next(b for b in app.button if b.label == "Entrar com a conta demo").click())
    # primeiro abre o "Como usar"; a dica espera, para não cobrir a janela no celular
    assert any(m.value.startswith("**1. Escolha o workspace") for m in app.markdown)
    assert not [t for t in app.toast if "também participa do workspace" in t.value]

    run(app)
    tips = [t.value for t in app.toast if "também participa do workspace" in t.value]
    assert tips
    assert "**Casa**" in tips[0]
    run(app)  # a dica aparece uma vez só
    assert not [t for t in app.toast if "também participa do workspace" in t.value]


def test_no_demo_tip_for_other_accounts(
    fake_api: FakeApi, logged_in: Callable[[AppTest], AppTest]
) -> None:
    fake_api.routes[("GET", "/workspaces")] = [PESSOAL, CASA]
    app = as_member(logged_in(AppTest.from_file(APP)))
    app.session_state["demo_tip"] = True  # sobrou de um login demo que falhou

    run(app)

    assert not [t for t in app.toast if "também participa do workspace" in t.value]
