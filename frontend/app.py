"""Interface web da FinTrack API (Streamlit).

Rodar: streamlit run frontend/app.py
A URL da API vem de FINTRACK_API_URL (padrão: a API de produção).
"""

import contextlib
import datetime as dt
import hashlib
import importlib
import os
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))

import api_client
import charts
import formatting
import session_cookie


def reload_if_changed(module: ModuleType) -> None:
    """O Streamlit Cloud troca os arquivos a cada deploy sem reiniciar o processo: o app.py
    é relido a cada execução, mas um módulo local já importado ficaria na versão antiga (o
    app novo chamando o cliente velho). Recarrega só quando o arquivo mudou: recarregar
    sempre trocaria as classes (ApiError) no meio da execução de outras sessões."""
    if getattr(module, "LOADED_MTIME", None) != Path(str(module.__file__)).stat().st_mtime_ns:
        importlib.reload(module)


reload_if_changed(api_client)
reload_if_changed(charts)
reload_if_changed(formatting)
reload_if_changed(session_cookie)

from api_client import ApiError, FinTrackClient, api_url  # noqa: E402
from formatting import (  # noqa: E402
    WEEKDAYS,
    bills_due,
    brl,
    brl_whole,
    due_text,
    month_before,
    month_options,
    month_range,
    percent,
    period_text,
)

DEMO_EMAIL = "demo@fintrack.dev"
BRASILIA = ZoneInfo("America/Sao_Paulo")
DEMO_PASSWORD = "demo1234"  # noqa: S105 - conta pública de demonstração
STATUS_LABEL = {"ok": "dentro da meta", "warning": "perto do limite", "exceeded": "estourou"}
ROLE_LABEL = {"owner": "dono", "admin": "admin", "editor": "editor", "viewer": "leitor"}
ROLE_HELP = {
    "admin": "Admin: lança, edita e gerencia membros e convites",
    "editor": "Editor: lança e edita",
    "viewer": "Leitor: só consulta",
}
ROLE_RANK = {"viewer": 0, "editor": 1, "admin": 2, "owner": 3}
DEFAULT_APP_URL = "https://lom-fintrack-api.streamlit.app"
READ_ONLY = "Você é **leitor** neste workspace: pode consultar tudo, mas não alterar."
# Sem config.toml (nos testes) as cores caem aqui; com ele, valem as do tema ativo.
FALLBACK_COLORS = {
    "primaryColor": "#1E40AF",
    "textColor": "#0F172A",
    "greenColor": "#059669",
    "redColor": "#DC2626",
    "orangeColor": "#D97706",
}
# cartão abaixo desta largura (px) desce para a linha de baixo: no celular ficam dois por
# linha, no computador cabem todos os pedidos
CARD_MIN_WIDTH = 150

st.set_page_config(
    page_title="FinTrack", page_icon=":material/account_balance_wallet:", layout="wide"
)

# Coluna principal mais larga e o resto compacto: no celular, descrição, valor e status
# aparecem sem precisar arrastar a tabela.
# Larguras em pixels somam ~340 no celular (descrição + valor + status), sem cortar
# "R$ 1.800,00" nem a descrição.
MEDIUM = st.column_config.TextColumn(width=150)
SMALL = st.column_config.TextColumn(width="small")
MONEY = st.column_config.TextColumn(width=100)
MONEY_COLUMNS = {"Valor", "Previsto", "Total"}


def theme_color(name: str, mode: str | None = None) -> str:
    """Cor do modo ativo (claro ou escuro), lida do config.toml: gráficos e selos seguem
    o tema sem repetir as cores no código. `mode` fixa um modo."""
    mode = mode or st.context.theme.type or "light"
    for option in (f"theme.{mode}.{name}", f"theme.{name}"):
        if value := st.get_option(option):
            return str(value)
    return FALLBACK_COLORS[name]


def logo_svg(primary: str, text: str) -> str:
    """Marca do FinTrack (carteira com linha de tendência) nas cores do tema."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="150" height="36" viewBox="0 0 150 36">'
        f'<rect x="1" y="3" width="30" height="30" rx="8" fill="{primary}"/>'
        '<path d="M8 23.5l5.5-5.5 4 4 7.5-8" fill="none" stroke="#fff" stroke-width="2.8"'
        ' stroke-linecap="round" stroke-linejoin="round"/>'
        f'<text x="40" y="25" fill="{text}" font-size="19" font-weight="700"'
        ' font-family="Segoe UI, Helvetica, Arial, sans-serif">FinTrack</text></svg>'
    )


def metric_grid(
    key: str,
    items: list[tuple[str, str, str | None]],
    per_row: int,
    extras: dict[str, dict[str, Any]] | None = None,
) -> None:
    """Cards de indicadores numa grade: até `per_row` por linha no computador; quando o
    cartão ficaria estreito (celular), a grade tira colunas sozinha. `extras` passa, por
    rótulo, variação e minigráfico para o st.metric."""
    with st.grid(per_row, min_column_width=CARD_MIN_WIDTH, gap="small", key=f"metrics-{key}"):
        for label, value, help_text in items:
            st.metric(
                label,
                value,
                help=help_text,
                border=True,
                height="stretch",
                **(extras or {}).get(label, {}),
            )


def previous_period(start: dt.date, end: dt.date) -> tuple[dt.date, dt.date]:
    """Os mesmos dias do mês anterior: 1 a 24/12 compara com 1 a 24/11 (salário e contas
    fixas caem nos mesmos dias, então a comparação é justa)."""
    return month_before(start), month_before(end)


def money_change(now: str | float, before: str | float) -> str:
    """Diferença em reais inteiros, com sinal: '+R$ 120' ou '-R$ 80'."""
    diff = float(now) - float(before)
    return ("+" if diff >= 0 else "") + brl_whole(diff)


def table(
    frame: pd.DataFrame,
    wide: str = "Descrição",
    alt: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Tabela com a coluna `wide` média e as outras pequenas; `extra` troca a configuração
    de colunas específicas (como os selos de status)."""
    config: dict[str, Any] = {
        c: MEDIUM if c == wide else MONEY if c in MONEY_COLUMNS else SMALL for c in frame.columns
    }
    st.dataframe(
        frame, hide_index=True, width="stretch", column_config=config | (extra or {}), alt=alt
    )


def status_badges(options: list[str], colors: list[str]) -> Any:
    """Coluna de selos coloridos (um por linha): a cor acompanha o texto, nunca sozinha."""
    return st.column_config.MultiselectColumn(
        "Status", options=options, color=colors, width="small"
    )


# ------------------------------------------------------------------ sessão


def client() -> FinTrackClient:
    return FinTrackClient(
        token=st.session_state.get("token"), workspace_id=st.session_state.get("workspace_id")
    )


def call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Executa uma chamada à API mostrando o erro na tela (e deslogando se o token expirou)."""
    try:
        return fn(*args, **kwargs)
    except ApiError as exc:
        if exc.status_code == 401 and st.session_state.get("token"):
            end_session()
            st.warning("Sua sessão expirou. Entre de novo.")
            st.rerun()
        st.error(exc.detail)
        st.stop()


def end_session() -> None:
    """Esquece tudo da sessão, inclusive o cookie que mantém o login ao recarregar."""
    st.session_state.clear()
    session_cookie.forget()


def restore_session(token: str) -> None:
    """Numa sessão nova (a página foi recarregada), entra de novo com o token do cookie.

    O navegador manda o token uma vez por carregamento. Ele é conferido na API: vencido ou
    revogado, o cookie é apagado e a pessoa vê o login."""
    if st.session_state.get("token"):
        return
    try:
        user = FinTrackClient(token).get("/users/me")
    except ApiError:
        session_cookie.forget()
        return
    st.session_state["token"] = token
    st.session_state["user"] = user
    st.session_state["help_seen"] = True  # o "Como usar" abre só no login, não ao recarregar
    if google_enabled() and st.user.is_logged_in:
        st.session_state["via_google"] = True  # para o Sair apagar também o do Google


# ------------------------------------------------------------------ workspaces


def load_workspaces(refresh: bool = False) -> list[dict[str, Any]]:
    """Workspaces da pessoa, guardados na sessão (recarregados quando mudam)."""
    if refresh or "workspaces" not in st.session_state:
        api = FinTrackClient(token=st.session_state.get("token"))
        st.session_state["workspaces"] = list(call(api.get, "/workspaces"))
    workspaces: list[dict[str, Any]] = st.session_state["workspaces"]
    return workspaces


def current_workspace() -> dict[str, Any]:
    by_id = {w["id"]: w for w in load_workspaces()}
    return by_id.get(st.session_state.get("workspace_id"), {"role": "viewer", "name": ""})


def can(needed: str) -> bool:
    return ROLE_RANK[current_workspace()["role"]] >= ROLE_RANK[needed]


def can_edit() -> bool:
    return can("editor")


def is_demo() -> bool:
    return bool(st.session_state.get("user", {}).get("email") == DEMO_EMAIL)


def demo_tip() -> None:
    """Logo depois de entrar com a conta demo: aponta para o workspace compartilhado."""
    if not st.session_state.pop("demo_tip", False) or not is_demo():
        return
    others = [w for w in load_workspaces() if w["id"] != st.session_state.get("workspace_id")]
    if others:
        # aviso flutuante: some sozinho e não empurra a página para baixo
        st.toast(
            f"A demo também participa do workspace **{others[0]['name']}**, a dois. "
            "Troque em **Workspace**, no menu lateral.",
            icon=":material/group:",
            duration="long",
        )


def switch_workspace(workspace_id: int | None, notice: str | None = None) -> None:
    """Troca de workspace na próxima execução (o seletor já foi desenhado nesta)."""
    load_workspaces(refresh=True)
    st.session_state["switch_to"] = workspace_id
    if notice:
        st.session_state["notice"] = notice
    st.rerun()


def workspace_picker() -> None:
    workspaces = load_workspaces()
    options = [w["id"] for w in workspaces]
    if "switch_to" in st.session_state:
        st.session_state["workspace_id"] = st.session_state.pop("switch_to")
    if st.session_state.get("workspace_id") not in options:
        default = next((w["id"] for w in workspaces if w["is_default"]), options[0])
        st.session_state["workspace_id"] = default
    by_id = {w["id"]: w for w in workspaces}
    st.selectbox(
        "Workspace",
        options,
        format_func=lambda i: f"{by_id[i]['name']} · {ROLE_LABEL[by_id[i]['role']]}",
        key="workspace_id",
    )


def invite_url(token: str) -> str:
    base = os.getenv("FINTRACK_APP_URL", DEFAULT_APP_URL).rstrip("/")
    return f"{base}/?convite={token}"


def discard_invite() -> None:
    st.session_state.pop("invite_token", None)
    if "convite" in st.query_params:
        del st.query_params["convite"]


def pending_invites() -> list[dict[str, Any]]:
    """Convites para o e-mail de quem entrou com o Google, buscados uma vez por sessão.

    O login do Google sai do app e volta numa sessão nova, sem o ?convite= do link: a API
    acha o convite pelo e-mail (confirmado pelo Google).
    """
    if not st.session_state.get("via_google"):
        return []
    if "pending_invites" not in st.session_state:
        try:
            st.session_state["pending_invites"] = list(client().get("/invites/mine"))
        except ApiError:
            st.session_state["pending_invites"] = []  # o aviso é um atalho: não trava o app
    return list(st.session_state["pending_invites"])


def drop_pending(invite_id: int) -> None:
    st.session_state["pending_invites"] = [
        i for i in st.session_state.get("pending_invites", []) if i["id"] != invite_id
    ]


def pending_invite_banner(invite: dict[str, Any]) -> None:
    with st.container(border=True):
        who = invite["invited_by_name"] or "Alguém"
        st.markdown(
            f"**{who}** convidou você para o workspace **{invite['workspace_name']}** "
            f"como **{ROLE_LABEL[invite['role']]}**."
        )
        accept_col, later_col = st.columns(2)
        if accept_col.button(
            "Aceitar convite", type="primary", width="stretch", key=f"invite-ok-{invite['id']}"
        ):
            try:
                joined = client().post(f"/invites/{invite['id']}/accept")
            except ApiError as exc:
                st.error(exc.detail)
                return
            drop_pending(invite["id"])
            switch_workspace(joined["id"], f"Você entrou no workspace {joined['name']}.")
        if later_col.button("Agora não", width="stretch", key=f"invite-later-{invite['id']}"):
            drop_pending(invite["id"])  # some nesta sessão; volta no próximo login
            st.rerun()


def invite_banner() -> None:
    """Convite aberto pelo link: mostra para onde leva e deixa aceitar."""
    token = st.session_state.get("invite_token")
    if not token:
        for invite in pending_invites():
            pending_invite_banner(invite)
        return
    api = client()
    with st.container(border=True):
        try:
            preview = api.post("/invites/preview", {"token": token})
        except ApiError as exc:
            st.error(f"Não deu para usar este convite: {exc.detail}")
            if st.button("Fechar aviso do convite"):
                discard_invite()
                st.rerun()
            return
        who = preview["invited_by_name"] or "Alguém"
        st.markdown(
            f"**{who}** convidou você para o workspace **{preview['workspace_name']}** "
            f"como **{ROLE_LABEL[preview['role']]}**."
        )
        accept_col, later_col = st.columns(2)
        if accept_col.button("Aceitar convite", type="primary", width="stretch"):
            try:
                joined = api.post("/invites/accept", {"token": token})
            except ApiError as exc:
                st.error(exc.detail)
                return
            discard_invite()
            switch_workspace(joined["id"], f"Você entrou no workspace {joined['name']}.")
        if later_col.button("Agora não", width="stretch"):
            discard_invite()
            st.rerun()


def author_column(rows: list[dict[str, Any]]) -> list[str] | None:
    """Nomes de quem lançou, só quando há mais gente lançando além de você."""
    me = st.session_state.get("user", {}).get("full_name")
    names = [r.get("created_by_name") for r in rows]
    if not any(name and name != me for name in names):
        return None
    return [name or "—" for name in names]


def login(email: str, password: str) -> None:
    api = FinTrackClient()
    try:
        st.session_state["token"] = api.login(email, password)
        st.session_state["user"] = FinTrackClient(st.session_state["token"]).get("/users/me")
    except ApiError as exc:
        st.error(exc.detail)
        return
    st.rerun()


def google_enabled() -> bool:
    """O botão do Google só aparece com a seção [auth] configurada nos secrets."""
    try:
        return "auth" in st.secrets
    except Exception:  # sem secrets.toml
        return False


def google_session() -> None:
    """Quem voltou do Google tem o ID token no cookie do Streamlit: troca pelo JWT da API."""
    if st.session_state.get("token") or not google_enabled() or not st.user.is_logged_in:
        return
    id_token = st.user.tokens.get("id")
    if not id_token:
        st.session_state["google_error"] = "o Streamlit não expôs o ID token (expose_tokens)"
        return
    try:
        result = FinTrackClient().google_login(id_token)
        user = FinTrackClient(result["access_token"]).get("/users/me")
    except ApiError as exc:
        st.session_state["google_error"] = exc.detail
        return
    st.session_state.pop("google_error", None)
    st.session_state["token"] = result["access_token"]
    st.session_state["user"] = user
    st.session_state["via_google"] = True
    if result.get("account_linked"):
        st.session_state["notice"] = (
            "Sua conta foi ligada ao Google. A partir de agora, entre pelo botão do Google."
        )


def google_login_section() -> None:
    if not google_enabled():
        return
    error = st.session_state.get("google_error")
    if error and st.user.is_logged_in:
        st.error(f"Não deu para entrar com o Google: {error}")
        if st.button("Tentar de novo com o Google", width="stretch"):
            st.session_state.pop("google_error", None)
            st.logout()
        return
    if st.button("Entrar com o Google", width="stretch"):
        st.login()


def legal_links() -> str:
    """Links da política de privacidade e dos termos (páginas servidas pela API)."""
    return f"[Privacidade]({api_url()}/privacidade) · [Termos de uso]({api_url()}/termos)"


def login_page() -> None:
    # centralizada e estreita no computador; no celular a largura cai para a da tela
    with (
        st.container(horizontal=True, horizontal_alignment="center"),
        st.container(width=560),
    ):
        login_body()


def login_body() -> None:
    st.title("FinTrack")
    st.caption("Importe extratos, categorize gastos automaticamente e acompanhe suas metas.")
    if farewell := st.session_state.pop("farewell", None):
        st.success(farewell)
    if st.session_state.get("invite_token"):
        st.info(
            "Você recebeu um convite para um workspace. Entre (ou crie a conta) com o e-mail "
            "que recebeu o convite para aceitar. Com o Google, o convite aparece sozinho "
            "depois de entrar."
        )
    with st.container(border=True):
        st.markdown("**Quer só conhecer?** Entre na conta demo, sem cadastro.")
        if st.button(
            "Entrar com a conta demo", type="primary", icon=":material/play_arrow:", width="stretch"
        ):
            st.session_state["demo_tip"] = True
            login(DEMO_EMAIL, DEMO_PASSWORD)
        st.caption(
            "A conta demo tem 6 meses de dados fictícios, um workspace dividido com outra "
            "pessoa e é recriada a cada deploy."
        )
    sign_in, sign_up = st.tabs(["Entrar", "Criar conta"])
    with sign_in:
        google_login_section()
        with st.form("login"):
            email = st.text_input("E-mail")
            password = st.text_input("Senha", type="password")
            if st.form_submit_button("Entrar", width="stretch"):
                login(email, password)
    with sign_up, st.form("register"):
        name = st.text_input("Nome")
        new_email = st.text_input("E-mail ")
        new_password = st.text_input("Senha (8+ caracteres, letras e números)", type="password")
        if st.form_submit_button("Criar conta", width="stretch"):
            try:
                FinTrackClient().register(new_email, name, new_password)
            except ApiError as exc:
                st.error(exc.detail)
            else:
                login(new_email, new_password)
    st.caption(legal_links())


# ------------------------------------------------------------------ dados de apoio


def accounts() -> list[dict[str, Any]]:
    return list(call(client().get, "/accounts"))


def categories() -> dict[int, str]:
    return {c["id"]: c["name"] for c in call(client().get, "/categories")}


CUSTOM_PERIOD = "personalizado"
NBSP = "\u00a0"


def create_category(name: str, kind: str) -> int:
    created = call(client().post, "/categories", {"name": name.strip(), "kind": kind})
    return int(created["id"])


def account_form(key: str = "account-new") -> None:
    """Nova conta (banco, cartão, dinheiro): em Configurações e onde ela faltar."""
    with st.form(key, border=True):
        st.markdown("**Nova conta**")
        left, right = st.columns(2, vertical_alignment="bottom")
        name = left.text_input("Nome", placeholder="Ex.: Nubank")
        kind = right.selectbox("Tipo", list(ACCOUNT_TYPE), format_func=ACCOUNT_TYPE.__getitem__)
        if st.form_submit_button("Criar conta", icon=":material/add:"):
            if not name.strip():
                st.error("Dê um nome para a conta.")
            else:
                call(client().post, "/accounts", {"name": name.strip(), "type": kind})
                st.toast(f"Conta {name.strip()} criada")
                st.rerun()


# ------------------------------------------------------------------ adicionar (todas as páginas)

ADD_CHOICES = {
    "lancamento": "Despesa ou receita",
    "receber": "A receber",
}
ADD_HELP = {
    "lancamento": "Um gasto ou uma receita do mês, já pago ou ainda por pagar. Entra em "
    "Meu mês e, se já foi pago de uma conta, também no Extrato e no Painel.",
    "receber": "Um valor que outra pessoa vai devolver para você. Entra em Meu mês, "
    "na aba A receber.",
}


@st.dialog("Adicionar", width="medium")
def add_dialog(default: str, kind: str = "expense") -> None:
    choice = st.segmented_control(
        "O que você quer registrar?",
        list(ADD_CHOICES),
        format_func=ADD_CHOICES.__getitem__,
        default=default,
        required=True,
        key=f"add-choice-{default}",
    )
    st.caption(ADD_HELP[choice])
    if choice == "receber":
        receivable_form()
    else:
        entry_form(kind)


def add_button(
    where: Any,
    default: str = "lancamento",
    kind: str = "expense",
    key: str = "add-open",
    label: str = "Adicionar",
) -> None:
    """O mesmo "Adicionar" no topo de cada página; muda só a opção que vem marcada."""
    primary = key == "add-open"
    if can_edit() and where.button(
        label, icon=":material/add:", type="primary" if primary else "secondary", key=key
    ):
        add_dialog(default, kind)


# (título, o que fazer, página de destino, estado que a página lê ao abrir)
HELP_STEPS: list[tuple[str, str, str | None, dict[str, Any]]] = [
    (
        "Escolha o workspace e o mês",
        "No menu lateral. Todas as páginas mostram o mesmo workspace e o mesmo mês.",
        None,
        {},
    ),
    (
        "Cadastre suas contas",
        "Conta corrente, cartão, poupança... Cada transação pertence a uma conta.",
        "configuracoes",
        {"secao": "cadastros"},
    ),
    (
        "Lance o mês ou importe o extrato",
        "Use o botão **Adicionar** no topo de qualquer página para uma despesa ou receita. "
        "Se preferir, mande o CSV ou OFX do banco no Extrato.",
        "extrato",
        {"aba": "importar"},
    ),
    (
        "Categorize o que faltou e crie regras",
        "Escolha a categoria na tabela. Com uma regra, as próximas importações já "
        "chegam categorizadas.",
        "extrato",
        {
            "aba": "lista",
            "tx-search": "",
            "tx-category": None,
            "tx-uncategorized": True,
            "tx-kind": "Todas",
            "tx-page": 1,
        },
    ),
    (
        "Defina metas no Painel",
        "Botão **Metas** no Painel: um limite por mês para cada categoria.",
        "painel",
        {},
    ),
    (
        "Acompanhe o mês",
        "Em **Meu mês** fica tudo: salário, contas, receitas extras, a receber e o que veio "
        "do extrato. Marque o que já pagou direto na tabela.",
        "meu-mes",
        {},
    ),
    (
        "Use a tela Hoje",
        "Contas vencendo, transações sem categoria e metas no limite, com a ação ao lado.",
        "hoje",
        {},
    ),
    (
        "Divida com alguém",
        "Em Configurações > Membros, convide quem divide as contas com você.",
        "configuracoes",
        {"secao": "membros"},
    ),
]


def go_to(path: str, state: dict[str, Any]) -> None:
    st.session_state.update(state)
    st.switch_page(st.session_state["nav_pages"][path])


@st.dialog("Como usar o FinTrack", width="medium")
def help_dialog() -> None:
    st.caption("Oito passos para sair da planilha. Dá para abrir de novo no menu lateral.")
    for number, (title, text, path, state) in enumerate(HELP_STEPS, start=1):
        # colunas fixas: com texto longo o botão ficaria ora ao lado, ora embaixo
        step, go = st.columns([4, 1], vertical_alignment="center")
        step.markdown(f"**{number}. {title}**  \n{text}")
        if path and go.button(
            "Ir para lá",
            icon=":material/arrow_forward:",
            type="tertiary",
            key=f"help-go-{number}",
            help=f"Abrir: {title}",
        ):
            go_to(path, state)


def needs_help() -> bool:
    """Abre sozinho na primeira vez de cada login: na demo e para quem ainda não tem nada."""
    if st.session_state.get("help_seen"):
        return False
    st.session_state["help_seen"] = True
    if is_demo():
        return True
    return can_edit() and not accounts()


def period_picker() -> None:
    """Mês do app todo, na barra lateral: vale para Painel, Meu mês e Extrato e
    fica no endereço (?mes=2026-12), então não se perde ao trocar de página."""
    today = dt.date.today()
    options = [*month_options(today), CUSTOM_PERIOD]
    st.selectbox(
        "Mês",
        options,
        index=options.index(today.strftime("%Y-%m")),
        format_func=lambda m: "Período personalizado" if m == CUSTOM_PERIOD else month_label(m),
        key="mes",
        bind="query-params",
    )
    if st.session_state.get("mes") == CUSTOM_PERIOD:
        st.date_input(
            "Período",
            value=(today.replace(day=1), today),
            format="DD/MM/YYYY",
            key="periodo",
        )


def selected_period() -> tuple[dt.date, dt.date]:
    today = dt.date.today()
    month = st.session_state.get("mes") or today.strftime("%Y-%m")
    if month == CUSTOM_PERIOD:
        chosen = st.session_state.get("periodo")
        if isinstance(chosen, (tuple, list)) and len(chosen) == 2:
            return chosen[0], chosen[1]
        return today.replace(day=1), today  # só uma data escolhida até agora
    try:
        return month_range(month, today)
    except ValueError:  # endereço com um mês inválido
        return month_range(today.strftime("%Y-%m"), today)


def default_day() -> dt.date:
    """Data que os formulários sugerem: hoje, se cair no período escolhido; senão o
    primeiro dia dele (quem está olhando out/2026 quase sempre lança em out/2026)."""
    start, end = selected_period()
    today = dt.date.today()
    return today if start <= today <= end else start


def selected_month() -> str:
    """O mês 'AAAA-MM' do planejamento: no período personalizado, o mês do início."""
    return selected_period()[0].strftime("%Y-%m")


def period_filters(key: str) -> tuple[dt.date, dt.date, int | None]:
    """O período vem da barra lateral; aqui só a conta (e o lembrete de qual é o período)."""
    start, end = selected_period()
    account_list = accounts()
    options = {"Todas as contas": None} | {a["name"]: a["id"] for a in account_list}
    row = st.container(horizontal=True, vertical_alignment="center")
    account = row.selectbox(
        "Conta", list(options), key=f"{key}-account", label_visibility="collapsed", width=260
    )
    row.caption(
        f":material/calendar_month: {period_text(start, end)} · troque em **Mês**, no menu lateral"
    )
    return start, end, options[account]


# ------------------------------------------------------------------ páginas


def first_steps() -> bool:
    """Para quem acabou de chegar: o que falta para o app ter números. Devolve se mostrou."""
    if not can_edit() or is_demo():
        return False
    api = client()
    has_account = bool(accounts())
    has_transactions = bool(has_account and call(api.get, "/transactions", limit=1)["total"])
    has_budget = bool(call(api.get, "/budgets"))
    if has_account and has_transactions and has_budget:
        return False
    with st.card("Primeiros passos", icon=":material/checklist:"):
        # (feito, o que fazer, onde fica, página e estado que ela lê ao abrir)
        steps = [
            (
                has_account,
                "Crie uma conta",
                "Configurações > Contas e categorias",
                "configuracoes",
                {"secao": "cadastros"},
            ),
            (
                has_transactions,
                "Importe um extrato do banco",
                "Extrato > Importar extrato",
                "extrato",
                {"aba": "importar"},
            ),
            (
                has_budget,
                "Dê um limite por mês a uma categoria",
                "Painel > botão Metas",
                "painel",
                {},
            ),
        ]
        for number, (done, what, where, path, state) in enumerate(steps, start=1):
            if done:
                st.markdown(f":material/check_circle: ~~{what}~~ · {where}")
                continue
            # o nome do passo é o próprio botão: no primeiro acesso, um clique leva até lá
            row = st.container(horizontal=True, vertical_alignment="center", gap="xsmall")
            if row.button(
                f"**{what}**",
                icon=":material/radio_button_unchecked:",
                type="tertiary",
                key=f"first-step-{number}",
                help=f"Abrir {where}",
            ):
                go_to(path, state)
            row.caption(where)
    return True


# ------------------------------------------------------------------ hoje


def today_page() -> None:
    """O que pede atenção agora, com a ação ao lado de cada item. Sempre o mês atual: é a
    tela de abrir o app, não a de analisar um mês."""
    head = st.container(horizontal=True, vertical_alignment="bottom")
    head.header("Hoje")
    add_button(head)
    today = dt.date.today()
    st.caption(
        f"{WEEKDAYS[today.weekday()].capitalize()}, {today:%d/%m/%Y} · o que pede atenção "
        "agora, sempre no mês atual"
    )
    first_steps()
    api = client()
    month = today.strftime("%Y-%m")
    plan = call(api.get, "/planning/summary", month=month)
    left, right = st.columns(2, gap="medium")
    with left:
        bills_card(bills_due(week_entries(plan, today), today), today)
    with right:
        uncategorized_card(today)
    left, right = st.columns(2, gap="medium")
    with left:
        budgets_card(month)
    with right:
        month_card(plan)


def week_entries(plan: dict[str, Any], today: dt.date) -> list[dict[str, Any]]:
    """As contas do mês atual (`plan`) e, se a semana passa do fim do mês, as do seguinte."""
    entries = list(plan["expenses"])
    if (today + dt.timedelta(days=7)).month != today.month:
        upcoming = (today.replace(day=28) + dt.timedelta(days=4)).strftime("%Y-%m")
        entries += call(client().get, "/planning/summary", month=upcoming)["expenses"]
    return list({e["id"]: e for e in entries}.values())  # cada conta uma vez só


def bills_card(due: list[dict[str, Any]], today: dt.date) -> None:
    with st.card("Contas a pagar", icon=":material/event_upcoming:"):
        if not due:
            st.caption("Nenhuma conta atrasada nem vencendo nos próximos 7 dias.")
            return
        for entry in due[:6]:
            when = due_text(dt.date.fromisoformat(entry["due_date"]), today)
            late = when.startswith("Atrasada")
            # espaço que não quebra: em tela estreita "R$" ficava numa linha e o valor na outra
            amount = brl(entry["actual_amount"] or entry["expected_amount"]).replace(" ", NBSP)
            # colunas que não empilham: com descrição longa o botão ia para a linha de baixo
            text, action = st.columns([2, 1], vertical_alignment="center", gap=None, wrap=False)
            text.markdown(
                f"**{entry['description']}** · {amount}  \n{':red[' + when + ']' if late else when}"
            )
            if can_edit() and action.button(
                "Paguei", icon=":material/check:", key=f"pay-{entry['id']}"
            ):
                call(client().patch, f"/planning/entries/{entry['id']}", {"status": "paid"})
                st.toast(f"{entry['description']} marcada como paga")
                st.rerun()
        if len(due) > 6:
            st.caption(f"E mais {len(due) - 6} em Meu mês.")
        if st.button("Abrir Meu mês", icon=":material/event_note:", type="tertiary"):
            st.switch_page(st.session_state["nav_pages"]["meu-mes"])


def uncategorized_card(today: dt.date) -> None:
    with st.card("Sem categoria", icon=":material/label_off:"):
        total = int(
            call(
                client().get,
                "/transactions",
                uncategorized=True,
                start_date=today.replace(day=1),
                end_date=today,
                limit=1,
            )["total"]
        )
        if not total:
            st.caption("Tudo categorizado neste mês.")
            return
        st.markdown(
            f"**{total} transaç{'ão' if total == 1 else 'ões'}** deste mês sem categoria: elas "
            "ficam de fora das metas e do gráfico por categoria."
        )
        if st.button("Categorizar", icon=":material/label:", type="primary", key="today-cat"):
            open_transactions(uncategorized=True)


def budgets_card(month: str) -> None:
    with st.card("Metas", icon=":material/flag:"):
        budgets = call(client().get, "/budgets/status", month=month)["budgets"]
        alert = [b for b in budgets if b["status"] in ("warning", "exceeded")]
        if not budgets:
            st.caption("Nenhuma meta ainda. Crie no Painel, no botão Metas.")
            return
        if not alert:
            st.caption(f"As {len(budgets)} metas estão dentro do limite.")
            return
        for budget in sorted(alert, key=lambda b: -float(b["percentage_used"])):
            text, action = st.columns([2, 1], vertical_alignment="center", gap=None, wrap=False)
            status = STATUS_LABEL[budget["status"]]
            color = "red" if budget["status"] == "exceeded" else "orange"
            text.markdown(
                f"**{budget['category_name']}** · :{color}[{status}]  \n"
                f"{brl_whole(budget['spent']).replace(' ', NBSP)} de "
                f"{brl_whole(budget['monthly_limit']).replace(' ', NBSP)} "
                f"({round(float(budget['percentage_used']))}%)"
            )
            if action.button(
                "Ver", icon=":material/list:", key=f"budget-see-{budget['category_id']}"
            ):
                open_transactions(budget["category_id"])


def month_card(plan: dict[str, Any]) -> None:
    """Os mesmos números de Meu mês (o mês todo, com o extrato), em três cartões."""
    with st.card("Resumo do mês", icon=":material/insights:"):
        metric_grid(
            "today",
            [
                ("Renda do mês", brl_whole(plan["total_income"]), income_note(plan)),
                ("Despesas do mês", brl_whole(plan["expenses_total"]), expenses_note(plan)),
                (
                    "Sobra prevista",
                    brl_whole(plan["forecast_surplus"]),
                    "Renda + a receber - todas as contas previstas do mês",
                ),
            ],
            per_row=3,
        )


def open_transactions(
    category_id: int | None = None, uncategorized: bool = False, kind: str = "Todas"
) -> None:
    """Do Painel para a lista do Extrato com os filtros prontos (o mês já é o mesmo)."""
    st.session_state["aba"] = "lista"
    st.session_state["tx-search"] = ""
    st.session_state["tx-category"] = category_id
    st.session_state["tx-uncategorized"] = uncategorized
    st.session_state["tx-kind"] = kind
    st.session_state["tx-page"] = 1
    # o gráfico guarda a barra clicada: sem limpar, voltar ao Painel mandaria de novo para cá
    for chart in ("grafico-categorias", "grafico-metas"):
        st.session_state.pop(chart, None)
    st.switch_page(st.session_state["nav_pages"]["extrato"])


DASH_CARDS = {
    "categories": "Despesas por categoria",
    "monthly": "Receitas e despesas",
    "budgets": "Metas do mês",
    "top_expenses": "Maiores despesas",
    "bills": "Contas a pagar",
    "accounts": "Saldo por conta",
    "extra_income": "Receitas extras do mês",
    "balance": "Evolução do saldo",
}
DASH_METRICS = {
    "income": "Receitas",
    "expenses": "Despesas",
    "net": "Saldo",
    "savings_rate": "Taxa de poupança",
    "month_income": "Renda do mês",
    "forecast": "Sobra prevista",
    "receivable": "A receber",
    "extra_income": "Receitas extras",
}
# os números e quadros que vêm do Meu mês (o mês todo, com o planejado), não só do Extrato
FROM_PLAN = {"month_income", "forecast", "receivable", "extra_income", "balance"}
DASH_DEFAULT = {
    "cards": ["categories", "monthly", "budgets", "top_expenses"],
    "metrics": ["income", "expenses", "net", "savings_rate"],
}
DASH_MAX_METRICS = 6


def known_layout(layout: dict[str, Any]) -> dict[str, list[str]]:
    """Só o que esta versão da tela sabe desenhar, sem repetir; sem número, o padrão."""
    cards = [c for c in dict.fromkeys(layout.get("cards") or []) if c in DASH_CARDS]
    metrics = [m for m in dict.fromkeys(layout.get("metrics") or []) if m in DASH_METRICS]
    return {"cards": cards, "metrics": metrics or list(DASH_DEFAULT["metrics"])}


def dashboard_layout() -> dict[str, list[str]]:
    """O layout do Painel desta pessoa, buscado uma vez por sessão. Na demo, que é pública,
    a escolha fica só nesta visita."""
    if "dash_layout" not in st.session_state:
        layout: dict[str, Any] = DASH_DEFAULT
        if not is_demo():
            # sem o layout salvo, o padrão: o Painel não pode deixar de abrir
            with contextlib.suppress(ApiError):
                layout = client().get("/users/me/dashboard")
        st.session_state["dash_layout"] = known_layout(layout)
    return dict(st.session_state["dash_layout"])


def save_dashboard_layout(layout: dict[str, list[str]] | None) -> bool:
    """Guarda (ou, com None, volta ao padrão). Devolve se deu certo."""
    if is_demo():
        st.session_state["dash_layout"] = known_layout(layout or DASH_DEFAULT)
        st.session_state["notice"] = "Na conta demo, o Painel personalizado vale só nesta visita."
        return True
    try:
        saved = (
            client().put("/users/me/dashboard", layout)
            if layout is not None
            else client().delete("/users/me/dashboard")
        )
    except ApiError as exc:
        st.error(f"Não deu para salvar o Painel: {exc.detail}")
        return False
    st.session_state["dash_layout"] = known_layout(saved)
    return True


def move_card(index: int, step: int) -> None:
    order = st.session_state["dash-order"]
    other = index + step
    if 0 <= other < len(order):
        order[index], order[other] = order[other], order[index]


def customize_button() -> None:
    if st.button("Personalizar", icon=":material/dashboard_customize:", key="dash-customize"):
        layout = dashboard_layout()
        hidden = [c for c in DASH_CARDS if c not in layout["cards"]]  # no fim da lista
        st.session_state["dash-order"] = layout["cards"] + hidden
        for card in DASH_CARDS:
            st.session_state[f"dash-show-{card}"] = card in layout["cards"]
        st.session_state["dash-metrics"] = layout["metrics"]
        customize_dialog()


@st.dialog("Personalizar o Painel", width="medium")
def customize_dialog() -> None:
    st.caption(
        "A escolha fica na sua conta: vale no computador e no celular. Renda do mês, Sobra "
        "prevista, A receber e Receitas extras vêm do Meu mês, com o que foi planejado."
    )
    chosen = st.pills(
        f"Números do topo (até {DASH_MAX_METRICS})",
        list(DASH_METRICS),
        selection_mode="multi",
        format_func=DASH_METRICS.__getitem__,
        key="dash-metrics",
    )
    st.markdown("**Quadros**")
    st.caption("Marque os que quer ver e use as setas para mudar a ordem.")
    order: list[str] = st.session_state["dash-order"]
    for index, card in enumerate(order):
        # na mesma linha, mesmo no celular: o nome à esquerda e as setas juntas à direita
        row = st.container(horizontal=True, vertical_alignment="center", gap="small", wrap=False)
        row.checkbox(DASH_CARDS[card], key=f"dash-show-{card}", width="stretch")
        row.button(
            "",
            icon=":material/arrow_upward:",
            key=f"dash-up-{card}",
            help=f"Subir {DASH_CARDS[card]}",
            disabled=index == 0,
            on_click=move_card,
            args=(index, -1),
        )
        row.button(
            "",
            icon=":material/arrow_downward:",
            key=f"dash-down-{card}",
            help=f"Descer {DASH_CARDS[card]}",
            disabled=index == len(order) - 1,
            on_click=move_card,
            args=(index, 1),
        )
    save, reset = st.columns(2)
    if save.button("Salvar", type="primary", icon=":material/check:", width="stretch"):
        metrics = [m for m in DASH_METRICS if m in (chosen or [])]
        if not metrics:
            st.error("Escolha pelo menos um número para o topo.")
        elif len(metrics) > DASH_MAX_METRICS:
            st.error(f"Escolha no máximo {DASH_MAX_METRICS} números para o topo.")
        else:
            cards = [c for c in order if st.session_state.get(f"dash-show-{c}")]
            if save_dashboard_layout({"cards": cards, "metrics": metrics}):
                st.rerun()
    restore = reset.button("Restaurar padrão", icon=":material/restart_alt:", width="stretch")
    if restore and save_dashboard_layout(None):
        st.rerun()


def dashboard_bills_card(api: Any) -> None:
    """As contas atrasadas e as dos próximos 7 dias, como na tela Hoje (sempre a partir de
    hoje, não do mês escolhido)."""
    today = dt.date.today()
    plan = call(api.get, "/planning/summary", month=today.strftime("%Y-%m"))
    bills_card(bills_due(week_entries(plan, today), today), today)


def accounts_card(api: Any) -> None:
    with st.card("Saldo por conta", icon=":material/account_balance:"):
        accounts = call(api.get, "/accounts")
        if not accounts:
            st.caption("Nenhuma conta cadastrada.")
            return
        total = sum(float(a["balance"]) for a in accounts)
        st.table(
            pd.DataFrame(
                {
                    "Conta": [a["name"] for a in accounts],
                    "Saldo": [brl(a["balance"]).replace(" ", NBSP) for a in accounts],
                }
            ),
            border="horizontal",
            hide_index=True,
            alt=f"Saldo de cada conta; somadas, {brl(total)}",
        )
        st.caption(f"Total: **{brl(total)}** · soma de todas as transações de cada conta")


def extra_income_card(api: Any, month: str, plan: dict[str, Any]) -> None:
    with st.card("Receitas extras do mês", icon=":material/savings:"):
        entries = call(api.get, "/planning/entries", month=month)
        incomes = [e for e in entries if e["kind"] == "income"]
        if not incomes:
            st.caption("Nenhuma receita extra neste mês. Lance em Adicionar, como receita.")
            return
        st.table(
            pd.DataFrame(
                {
                    "Descrição": [e["description"] for e in incomes],
                    "Valor": [
                        brl(e["actual_amount"] or e["expected_amount"]).replace(" ", NBSP)
                        for e in incomes
                    ],
                    "Situação": [RECEIVED_TEXT.get(e["status"], e["status"]) for e in incomes],
                }
            ),
            border="horizontal",
            hide_index=True,
            alt=f"Receitas extras do mês; somadas, {brl(plan['extra_income'])}",
        )
        st.caption(f"Total: **{brl(plan['extra_income'])}** · contam só neste mês")


def dashboard_balance_card(plan: dict[str, Any], month: str) -> None:
    with st.card("Evolução do saldo", icon=":material/show_chart:"):
        balance_section(plan, month)


def categories_card(api: Any, params: dict[str, Any]) -> None:
    with st.card("Despesas por categoria", icon=":material/donut_small:") as card:
        if card.header_extras.button(
            "Ver despesas", icon=":material/list:", key="see-expenses", type="tertiary"
        ):
            open_transactions(kind="Despesas")
        report = call(api.get, "/reports/by-category", **params)
        if not report["categories"]:
            st.caption("Nenhuma despesa no período.")
        else:
            frame = pd.DataFrame(report["categories"])
            frame = pd.DataFrame(
                {
                    "categoria": frame["category_name"],
                    "total": frame["total"].astype(float),
                    "valor": frame["total"].map(brl),
                    "parte": frame["percentage"].astype(float).map(percent),
                }
            )
            biggest = frame.nlargest(1, "total").iloc[0]
            spec = charts.category_bars(frame)
            event = st.echarts_chart(
                spec,
                key="grafico-categorias",
                height=charts.bars_height(len(frame)),
                on_select="rerun",
                alt=f"Despesas por categoria; a maior é {biggest['categoria']}, "
                f"com {biggest['valor']}",
            )
            ids = {c["category_name"]: c["category_id"] for c in report["categories"]}
            if (index := charts.selected_index(event)) is not None:
                name = spec["dataset"]["source"]["categoria"].iloc[index]
                open_transactions(ids.get(name), uncategorized=ids.get(name) is None)
            st.caption("Clique numa barra para ver as transações da categoria.")


def monthly_card(moved: list[dict[str, Any]]) -> None:
    with st.card("Receitas e despesas por mês", icon=":material/bar_chart:"):
        if not moved:
            st.caption("Nenhuma movimentação nos últimos 12 meses.")
        else:
            frame = pd.DataFrame(
                {
                    "mes": [short_month(m["month"]) for m in moved],
                    "receitas": [float(m["income"]) for m in moved],
                    "despesas": [abs(float(m["expenses"])) for m in moved],
                    "receitas_txt": [brl(m["income"]) for m in moved],
                    "despesas_txt": [brl(abs(float(m["expenses"]))) for m in moved],
                }
            )
            st.echarts_chart(
                charts.monthly_bars(frame, theme_color("greenColor"), theme_color("redColor")),
                key="grafico-mensal",
                alt=f"Receitas e despesas por mês, de {frame['mes'].iloc[0]} "
                f"a {frame['mes'].iloc[-1]}",
            )


def dashboard_budgets_card(api: Any, start: dt.date) -> None:
    with st.card("Metas do mês", icon=":material/flag:") as card:
        budgets = call(api.get, "/budgets/status", month=start.strftime("%Y-%m"))["budgets"]
        if can_edit():
            with card.header_extras.popover("Metas", icon=":material/tune:"):
                budgets_manager()
        if not budgets:
            st.caption(
                "Nenhuma meta ainda. Use **Metas**, no canto deste cartão, para dar um "
                "limite por mês a uma categoria."
                if can_edit()
                else "Nenhuma meta cadastrada."
            )
        else:
            frame = pd.DataFrame(
                {
                    "categoria": [b["category_name"] for b in budgets],
                    "uso": [float(b["percentage_used"]) for b in budgets],
                    "nivel": [charts.BUDGET_LEVEL[b["status"]] for b in budgets],
                    # na ponta da barra, sem precisar passar o mouse: status e valores
                    "rotulo": [
                        f"{round(float(b['percentage_used']))}% · {STATUS_LABEL[b['status']]}\n"
                        f"{brl_whole(b['spent'])} de {brl_whole(b['monthly_limit'])}"
                        for b in budgets
                    ],
                    "detalhe": [
                        f"{brl(b['spent'])} de {brl(b['monthly_limit'])} "
                        f"({percent(float(b['percentage_used']))})"
                        for b in budgets
                    ],
                }
            )
            over = [b["category_name"] for b in budgets if b["status"] == "exceeded"]
            event = st.echarts_chart(
                charts.budget_bars(
                    frame,
                    theme_color("greenColor"),
                    theme_color("orangeColor"),
                    theme_color("redColor"),
                ),
                height=charts.bars_height(len(frame), charts.BUDGET_ROW_HEIGHT),
                key="grafico-metas",
                on_select="rerun",
                alt="Uso das metas do mês; "
                + (f"estourou: {', '.join(over)}" if over else "nenhuma estourou"),
            )
            if (index := charts.selected_index(event)) is not None and index < len(budgets):
                open_transactions(budgets[index]["category_id"])
            st.caption("Clique numa meta para ver o que entrou nela.")


def top_expenses_card(api: Any, params: dict[str, Any]) -> None:
    with st.card("Maiores despesas", icon=":material/receipt_long:") as card:
        if card.header_extras.button(
            "Ver todas", icon=":material/list:", key="see-top", type="tertiary"
        ):
            open_transactions(kind="Despesas")
        top = pd.DataFrame(call(api.get, "/reports/top-expenses", limit=8, **params)["items"])
        if top.empty:
            st.caption("Nenhuma despesa no período.")
        else:
            # tabela simples: no celular o texto quebra em vez de cortar o valor, e não há
            # barra de ferramentas por cima do cabeçalho
            st.table(
                pd.DataFrame(
                    {
                        "Descrição": top["description"],
                        # espaço que não quebra: "R$" e o número ficam na mesma linha
                        "Valor": top["amount"].map(
                            lambda v: brl(abs(float(v))).replace(" ", "\u00a0")
                        ),
                        "Data": pd.to_datetime(top["date"]).dt.strftime("%d/%m"),
                    }
                ),
                border="horizontal",
                hide_index=True,
                alt="As maiores despesas do período",
            )


def dashboard() -> None:
    head = st.container(horizontal=True, vertical_alignment="bottom")
    head.header("Painel")
    start, end, account_id = period_filters("dash")
    with head.popover("Baixar relatório", icon=":material/download:"):
        export_section(start, end, account_id)
    with head:
        customize_button()
    add_button(head)
    api = client()
    params = {"start_date": start, "end_date": end, "account_id": account_id}
    summary = call(api.get, "/reports/summary", **params)
    prev_start, prev_end = previous_period(start, end)
    before = call(
        api.get,
        "/reports/summary",
        start_date=prev_start,
        end_date=prev_end,
        account_id=account_id,
    )
    months = call(api.get, "/reports/monthly", account_id=account_id)["months"]
    # só os meses com movimento: os vazios do começo do ano apertavam o gráfico
    moved = [m for m in months if float(m["income"]) or float(m["expenses"])]
    trend = moved[-6:]
    compared = "vs. mês anterior"
    rate_now, rate_before = summary["savings_rate"], before["savings_rate"]
    rate_delta = (
        f"{rate_now - rate_before:+.1f} p.p.".replace(".", ",", 1)
        if rate_now is not None and rate_before is not None
        else None
    )
    metric_values: dict[str, tuple[str, str | None]] = {
        "income": (brl_whole(summary["income"]), "Entradas do Extrato no período"),
        "expenses": (brl_whole(summary["expenses"]), "Saídas do Extrato no período"),
        "net": (brl_whole(summary["net"]), "Receitas - despesas do Extrato"),
        "savings_rate": (percent(summary["savings_rate"]), "Quanto da receita sobrou"),
    }
    extras: dict[str, dict[str, Any]] = {
        "Receitas": {
            "delta": money_change(summary["income"], before["income"]),
            "delta_description": compared,
            "chart_data": [float(m["income"]) for m in trend],
        },
        "Despesas": {
            "delta": money_change(summary["expenses"], before["expenses"]),
            "delta_color": "inverse",  # gastar mais é ruim: fica vermelho
            "delta_description": compared,
            "chart_data": [abs(float(m["expenses"])) for m in trend],
        },
        "Saldo": {
            "delta": money_change(summary["net"], before["net"]),
            "delta_description": compared,
            "chart_data": [float(m["net"]) for m in trend],
        },
        "Taxa de poupança": {"delta": rate_delta, "delta_description": compared},
    }
    layout = dashboard_layout()
    month = selected_month()
    plan: dict[str, Any] = {}
    if FROM_PLAN & {*layout["metrics"], *layout["cards"]}:  # só busca o Meu mês se precisar
        plan = call(api.get, "/planning/summary", month=month)
        metric_values |= {
            "month_income": (brl_whole(plan["total_income"]), income_note(plan)),
            "forecast": (
                brl_whole(plan["forecast_surplus"]),
                "Renda + a receber - todas as contas previstas do mês",
            ),
            "receivable": (brl_whole(plan["receivables_total"]), "A receber, ainda pendente"),
            "extra_income": (
                brl_whole(plan["extra_income"]),
                "Freelas e outras receitas que contam só neste mês",
            ),
        }
    metric_grid(
        "dash",
        [(DASH_METRICS[m], *metric_values[m]) for m in layout["metrics"] if m in metric_values],
        # 5 ou 6 números ficam em duas linhas de 3, em vez de 4 + 1 ou 4 + 2
        per_row=len(layout["metrics"]) if len(layout["metrics"]) <= 4 else 3,
        extras=extras,
    )
    builders: dict[str, Callable[[], None]] = {
        "categories": lambda: categories_card(api, params),
        "monthly": lambda: monthly_card(moved),
        "budgets": lambda: dashboard_budgets_card(api, start),
        "top_expenses": lambda: top_expenses_card(api, params),
        "bills": lambda: dashboard_bills_card(api),
        "accounts": lambda: accounts_card(api),
        "extra_income": lambda: extra_income_card(api, month, plan),
        "balance": lambda: dashboard_balance_card(plan, month),
    }
    shown = [builders[c] for c in layout["cards"] if c in builders]
    if not shown:
        st.caption("Nenhum quadro escolhido. Use **Personalizar** para escolher o que ver aqui.")
    for pair in range(0, len(shown), 2):
        row = shown[pair : pair + 2]
        if len(row) == 1:  # o último, sozinho, usa a largura toda
            row[0]()
            continue
        left, right = st.columns(2, gap="medium")
        with left:
            row[0]()
        with right:
            row[1]()


TRANSACTION_SECTIONS = {
    "lista": "Transações",
    "importar": "Importar extrato",
    "regras": "Regras",
}


def section_picker(key: str, sections: dict[str, str], default: str) -> str:
    """Seções de uma página, guardadas no endereço (?aba=importar) para dar para compartilhar."""
    return str(
        st.segmented_control(
            "Seção",
            list(sections),
            format_func=sections.__getitem__,
            default=default,
            required=True,
            key=key,
            bind="query-params",
            label_visibility="collapsed",
        )
    )


def transactions_page(section: str = "lista") -> None:
    head = st.container(horizontal=True, vertical_alignment="bottom")
    head.header("Extrato")
    add_button(head)
    st.caption(
        "O que passou pelas suas contas: importe o arquivo do banco, categorize e corrija. "
        "Os totais do mês ficam em Meu mês."
    )
    chosen = section_picker("aba", TRANSACTION_SECTIONS, section)
    # só a seção escolhida roda: as outras não fazem chamadas à API
    {"lista": transactions_list, "importar": import_section, "regras": rules_section}[chosen]()


def import_page() -> None:
    transactions_page("importar")


def rules_page() -> None:
    transactions_page("regras")


def budgets_manager() -> None:
    """Criar, mudar e remover o limite mensal de uma categoria de despesa."""
    expense = {
        c["id"]: c["name"] for c in call(client().get, "/categories") if c["kind"] == "expense"
    }
    current = {b["category_id"]: b for b in call(client().get, "/budgets")}
    with st.form("budget-form", border=False):
        category = (
            st.selectbox(
                "Categoria",
                list(expense),
                format_func=lambda c: expense[c] + (" (já tem meta)" if c in current else ""),
            )
            if expense
            else None
        )
        new_name = st.text_input(
            "Ou crie uma categoria" if expense else "Categoria",
            placeholder="Ex.: Pets",
            key="budget-new-category",
        )
        limit = st.number_input("Limite por mês (R$)", min_value=1.0, value=500.0, step=50.0)
        if st.form_submit_button("Salvar meta", type="primary", width="stretch"):
            if new_name.strip():
                category = create_category(new_name, "expense")
                expense[category] = new_name.strip()
            if category is None:
                st.error("Escolha ou crie uma categoria.")
                return
            if category in current:
                budget_id = current[category]["id"]
                call(client().patch, f"/budgets/{budget_id}", {"monthly_limit": money(limit)})
            else:
                call(
                    client().post,
                    "/budgets",
                    {"category_id": category, "monthly_limit": money(limit)},
                )
            st.toast(f"Meta de {expense[category]}: {brl(limit)} por mês")
            st.rerun()
    if current:
        st.divider()
        target = st.selectbox(
            "Remover a meta de",
            list(current),
            format_func=lambda c: expense.get(c, "?"),
            key="budget-remove",
        )
        if st.button("Remover meta", icon=":material/delete:", width="stretch"):
            call(client().delete, f"/budgets/{current[target]['id']}")
            st.toast(f"Meta de {expense.get(target, '?')} removida")
            st.rerun()


def transfers_section(start: dt.date, end: dt.date) -> None:
    """Pares que parecem dinheiro entre as contas da pessoa (a fatura do cartão paga pela
    conta corrente): marcados, saem das receitas e despesas e não contam duas vezes.

    O lugar fica sempre ocupado (vazio quando não há pares), como o das ligações em Meu mês."""
    box = st.container(key="transfers")
    if not can_edit():
        return
    found = call(
        client().get, "/transactions/transfers/suggestions", start_date=start, end_date=end
    )
    if not found:
        return
    names = {a["id"]: a["name"] for a in accounts()}

    def side(t: dict[str, Any]) -> str:
        day = dt.date.fromisoformat(t["date"]).strftime("%d/%m")
        return f"{names.get(t['account_id'], '?')} · {day} · {t['description']}"

    with box.container(border=True):
        st.markdown(f"**{len(found)} par(es) parecem dinheiro entre as suas contas**")
        st.caption(
            "O mesmo valor saiu de uma conta e entrou em outra, como a fatura do cartão paga "
            "pela conta corrente. Marcado como transferência, continua no saldo de cada conta, "
            "mas sai das receitas e despesas (as compras já estão no cartão)."
        )
        frame = pd.DataFrame(
            {
                "Marcar": [True] * len(found),
                "Valor": [brl(abs(float(p["outgoing"]["amount"]))) for p in found],
                "Saiu de": [side(p["outgoing"]) for p in found],
                "Entrou em": [side(p["incoming"]) for p in found],
            }
        )
        ids = [(p["outgoing"]["id"], p["incoming"]["id"]) for p in found]
        edited = st.data_editor(
            frame,
            hide_index=True,
            width="stretch",
            disabled=[c for c in frame.columns if c != "Marcar"],
            key="transfers-" + hashlib.sha256(str(ids).encode()).hexdigest()[:12],
            column_config={
                "Marcar": st.column_config.CheckboxColumn("Marcar", width="small"),
                "Valor": st.column_config.TextColumn(width=100),
                "Saiu de": MEDIUM,
                "Entrou em": MEDIUM,
            },
        )
        chosen = [ids[i] for i in range(len(found)) if bool(edited["Marcar"].iloc[i])]
        if st.button(
            f"Marcar {len(chosen)} como transferência",
            type="primary",
            icon=":material/swap_horiz:",
            disabled=not chosen,
            key="transfers-accept",
        ):
            pairs = [{"outgoing_id": o, "incoming_id": i} for o, i in chosen]
            call(client().post, "/transactions/transfers", {"pairs": pairs})
            st.toast(f"{len(chosen)} transferência(s) marcada(s)")
            st.rerun()


def bill_warnings_section(start: dt.date, end: dt.date, key: str) -> None:
    """Fatura do cartão ligada a uma conta do mês, com as compras do cartão já importadas:
    as compras contam duas vezes. O aviso explica e oferece a correção em um clique.

    O lugar fica sempre ocupado (vazio sem aviso), para a página não pular."""
    box = st.container(key=f"{key}-bills")
    if not can_edit():
        return
    found = call(
        client().get, "/transactions/transfers/bill-warnings", start_date=start, end_date=end
    )
    for warning in found:
        payment = warning["transaction"]
        day = dt.date.fromisoformat(payment["date"]).strftime("%d/%m")
        with box:
            st.warning(
                f"O pagamento de {brl(abs(float(payment['amount'])))} em {day} "
                f'("{payment["description"]}") está ligado à conta '
                f"**{warning['entry_description']}** de Meu mês, e as compras do cartão "
                f"({brl(warning['card_purchases'])} no ciclo) "
                "já estão no sistema. Assim, o mesmo gasto conta duas vezes.\n\n"
                "A correção exclui essa conta só deste mês e marca o pagamento (e o crédito no "
                "cartão, se já veio) como transferência entre as suas contas. Nos próximos meses, "
                "não planeje a fatura: as compras do cartão já contam.",
                icon=":material/warning:",
                title="Fatura do cartão contando duas vezes",
            )
            if st.button(
                "Corrigir: marcar como transferência",
                icon=":material/swap_horiz:",
                key=f"{key}-bill-fix-{payment['id']}",
            ):
                call(client().post, f"/transactions/{payment['id']}/bill-as-transfer")
                st.toast("Fatura corrigida: agora ela é uma transferência")
                st.rerun()


def transactions_list() -> None:
    start, end, account_id = period_filters("tx")
    transfers_section(start, end)
    bill_warnings_section(start, end, "tx")
    names = categories()
    search_col, category_col, kind_col, check_col = st.columns(
        [2, 1.4, 1, 1], vertical_alignment="bottom"
    )
    search = search_col.text_input("Buscar na descrição", key="tx-search")
    if st.session_state.get("tx-category") not in (None, *names):
        st.session_state["tx-category"] = None  # categoria apagada ou de outro workspace
    category_id = category_col.selectbox(
        "Categoria",
        [None, *names],
        format_func=lambda c: "Todas" if c is None else names[c],
        key="tx-category",
    )
    kind_label = kind_col.selectbox("Tipo", ["Todas", "Despesas", "Receitas"], key="tx-kind")
    only_uncategorized = check_col.checkbox("Só sem categoria", key="tx-uncategorized")
    page_size = 50
    page = int(st.session_state.get("tx-page", 1))

    result = call(
        client().get,
        "/transactions",
        start_date=start,
        end_date=end,
        account_id=account_id,
        search=search or None,
        category_id=category_id,
        kind={"Despesas": "expense", "Receitas": "income"}.get(kind_label),
        uncategorized=True if only_uncategorized else None,
        limit=page_size,
        offset=(int(page) - 1) * page_size,
    )
    pages = max(1, -(-int(result["total"]) // page_size))
    bar = st.container(horizontal=True, vertical_alignment="center")
    bar.caption(f"{result['total']} transações · página {min(page, pages)} de {pages}")
    if pages > 1:
        bar.number_input("Página", min_value=1, max_value=pages, step=1, key="tx-page", width=140)
    if not result["items"]:
        return
    account_names = {a["id"]: a["name"] for a in accounts()}
    frame = pd.DataFrame(result["items"])
    shown = pd.DataFrame(
        {
            "Descrição": frame["description"],
            "Valor": frame["amount"].map(brl),
            "Data": pd.to_datetime(frame["date"]).dt.strftime("%d/%m/%Y"),
            "Categoria": frame["category_id"].map(names).fillna("Sem categoria"),
            "Origem": frame["categorized_by"]
            .map({"rule": "regra", "manual": "manual"})
            .fillna("—"),
            "Conta": frame["account_id"].map(account_names),
        }
    )
    if (authors := author_column(result["items"])) is not None:
        shown["Lançado por"] = authors
    if frame.get("is_transfer", pd.Series(dtype=bool)).fillna(False).any():
        # fora das receitas e despesas: a tabela mostra por que não somam
        shown["Transferência"] = frame["is_transfer"].map({True: "Sim", False: ""})
    if not can_edit():
        table(shown)
        return
    ids = list(frame["id"])
    category_table(shown, ids, names, "tx")
    transaction_fix_section(result["items"], shown, account_names)


def keep_choice(key: str, value: Any) -> None:
    """Depois de corrigir, o nome do item na lista muda. O navegador guarda o nome antigo
    e, no próximo clique em qualquer widget, mandaria um valor que não existe mais: o
    Streamlit voltaria a seleção para o primeiro item (e "Excluir" pegaria o item errado).
    Gravar a escolha de novo faz o navegador trocar o nome guardado pelo novo. O widget já
    foi desenhado nesta execução, então a escolha fica guardada para a próxima."""
    st.session_state[f"_keep_{key}"] = value


def restore_choice(key: str, options: list[Any]) -> None:
    """Aplica a escolha guardada por `keep_choice`, antes de desenhar o widget."""
    if (value := st.session_state.pop(f"_keep_{key}", None)) in options:
        st.session_state[key] = value


def transaction_fix_section(
    items: list[dict[str, Any]], shown: pd.DataFrame, account_names: dict[int, str]
) -> None:
    """Corrigir conta, data, descrição, valor ou observações de uma transação, ou excluí-la.
    A categoria se troca direto na tabela."""
    panel = st.expander(
        "Corrigir ou excluir uma transação",
        icon=":material/edit:",
        key="tx-fix-panel",
        on_change="rerun",
    )
    with panel:
        if not panel.open:  # fechado: nada a montar
            return
        by_id = {t["id"]: t for t in items}
        labels = {
            t["id"]: f"{shown['Data'].iloc[n]} · {shown['Descrição'].iloc[n]} · "
            f"{shown['Valor'].iloc[n]}"
            for n, t in enumerate(items)
        }
        restore_choice("tx-fix", list(by_id))
        target = st.selectbox(
            "Transação", list(by_id), format_func=labels.__getitem__, key="tx-fix"
        )
        tx = by_id[target]
        amount = abs(float(tx["amount"]))
        # contas do mês da transação que ela pode ter pago (gasto paga despesa; receita,
        # entrada ou a receber)
        spent = float(tx["amount"]) < 0
        payable = {
            e["id"]: f"{ENTRY_KIND_TEXT[e['kind']]} · {entry_label(e)}"
            for e in call(client().get, "/planning/entries", month=tx["date"][:7])
            if (e["kind"] == "expense") == spent
        }
        with st.form(f"tx-fix-{target}", border=False):
            description = st.text_input("Descrição", value=tx["description"])
            left, right = st.columns(2)
            kind = left.segmented_control(
                "Tipo",
                ["Despesa", "Receita"],
                default="Receita" if float(tx["amount"]) > 0 else "Despesa",
                required=True,
            )
            value = right.number_input("Valor (R$)", min_value=0.01, value=amount, step=1.0)
            left, right = st.columns(2)
            day = left.date_input(
                "Data", value=dt.date.fromisoformat(tx["date"]), format="DD/MM/YYYY"
            )
            options = list(account_names)
            account = right.selectbox(
                "Conta",
                options,
                index=options.index(tx["account_id"]) if tx["account_id"] in options else 0,
                format_func=account_names.__getitem__,
            )
            notes = st.text_area("Observações", value=tx.get("notes") or "", height=68)
            transfer = st.checkbox(
                "Transferência entre as minhas contas",
                value=bool(tx.get("is_transfer")),
                help="Ex.: a fatura do cartão paga pela conta corrente, ou guardar na poupança. "
                "Continua no saldo da conta, mas não conta como receita nem despesa.",
            )
            linked = tx.get("planned_entry_id")
            link_options = [None, *payable]
            link = st.selectbox(
                "Pagou qual conta do mês?",
                link_options,
                index=link_options.index(linked) if linked in link_options else 0,
                format_func=lambda e: "Nenhuma (gasto avulso)" if e is None else payable[e],
                help="Ligada, a conta fica paga com o valor desta transação e o mesmo gasto "
                "não conta duas vezes em Meu mês.",
            )
            saved = st.form_submit_button("Salvar correção", type="primary", icon=":material/save:")
        if saved:
            if not description.strip():
                st.error("A descrição não pode ficar vazia.")
            elif transfer and link is not None:
                st.error(
                    "Uma transferência entre as suas contas não paga uma conta do mês: escolha "
                    'Nenhuma em "Pagou qual conta do mês?".'
                )
            elif changes := formatting.transaction_changes(
                tx,
                account_id=account,
                date=day,
                description=description,
                amount=value,
                income=kind == "Receita",
                notes=notes,
                planned_entry_id=link,
                is_transfer=transfer,
            ):
                call(client().patch, f"/transactions/{target}", changes)
                keep_choice("tx-fix", target)
                st.toast("Transação corrigida")
                st.rerun()
        st.divider()
        sure = st.checkbox(f"Quero excluir: {labels[target]}", key=f"tx-delete-sure-{target}")
        if st.button("Excluir transação", icon=":material/delete:", disabled=not sure):
            call(client().delete, f"/transactions/{target}")
            st.toast("Transação excluída")
            st.rerun()


def category_table(shown: pd.DataFrame, ids: list[Any], names: dict[int, str], prefix: str) -> None:
    """Tabela em que só a Categoria se edita, com um botão para salvar as trocas de uma vez.
    A chave muda com as linhas: outra página ou outro filtro começa sem edições pendentes."""
    edited = st.data_editor(
        shown,
        hide_index=True,
        width="stretch",
        disabled=[c for c in shown.columns if c != "Categoria"],
        key=f"{prefix}-editor-" + hashlib.sha256(str(ids).encode()).hexdigest()[:12],
        column_config={
            "Descrição": MEDIUM,
            "Valor": MONEY,
            "Categoria": st.column_config.SelectboxColumn(
                "Categoria",
                options=["Sem categoria", *sorted(set(names.values()))],
                required=True,
                width=150,
                help="Clique para trocar. A troca vale como categorização manual.",
            ),
        },
    )
    changed = [
        i for i in range(len(shown)) if edited["Categoria"].iloc[i] != shown["Categoria"].iloc[i]
    ]
    if changed and st.button(
        f"Salvar {len(changed)} categoria(s)",
        type="primary",
        icon=":material/save:",
        key=f"{prefix}-save",
    ):
        by_name = {name: category_id for category_id, name in names.items()}
        for i in changed:
            call(
                client().patch,
                f"/transactions/{ids[i]}",
                {"category_id": by_name.get(edited["Categoria"].iloc[i])},
            )
        st.toast(f"{len(changed)} categoria(s) salva(s)")
        st.rerun()


def import_section() -> None:
    st.caption(
        "CSV da conta ou da fatura do Nubank, OFX ou CSV com colunas de data, descrição e valor. "
        "Reenviar o mesmo arquivo não duplica nada."
    )
    account_list = accounts()
    if not account_list:
        st.info("Crie a conta do extrato primeiro (o banco ou o cartão de onde ele veio).")
        if can_edit():
            account_form("import-account-new")
        return
    by_name = {a["name"]: a["id"] for a in account_list}
    uploaded = None
    if can_edit():
        account = st.selectbox("Conta de destino", list(by_name))
        uploaded = st.file_uploader("Arquivo", type=["csv", "ofx", "txt"])
    if uploaded is not None and st.button("Importar", type="primary"):
        result = call(
            client().upload_statement, by_name[account], uploaded.name, uploaded.getvalue()
        )
        # guardado: categorizar as linhas faz a página rodar de novo, e o resultado continua
        st.session_state["last_import"] = {
            **result,
            "workspace_id": st.session_state.get("workspace_id"),
        }
    last = st.session_state.get("last_import")
    if last and last.get("workspace_id") == st.session_state.get("workspace_id") and can_edit():
        import_followup(last)

    st.subheader("Histórico")
    history = call(client().get, "/imports")
    if not history:
        st.caption("Nenhuma importação ainda.")
        return
    when = {h["id"]: statement_when(h) for h in history}
    table(
        pd.DataFrame(
            {
                "Quando": [when[h["id"]] for h in history],
                "Arquivo": [h["filename"] for h in history],
                "Formato": [FORMAT_LABEL.get(h["format"], h["format"]) for h in history],
                "Importadas": [h["imported_count"] for h in history],
                "Já existiam": [h["duplicate_count"] for h in history],
                "Com erro": [h["error_count"] for h in history],
                "Por": [h.get("created_by_name") or "—" for h in history],
            }
        ),
        wide="Arquivo",
        alt="Extratos importados, do mais recente para o mais antigo",
    )
    if not can_edit():
        return
    names = {h["id"]: f"{when[h['id']]} · {h['filename']}" for h in history}
    with st.expander("Desfazer uma importação"):
        to_undo = st.selectbox("Importação", list(names), format_func=names.__getitem__)
        sure = st.checkbox("Apagar as transações que ela criou", key="undo-statement-sure")
        if st.button("Desfazer", icon=":material/undo:", disabled=not sure):
            deleted = call(client().delete, f"/imports/{to_undo}")
            st.success(f"{deleted['deleted_transactions']} transações apagadas.")


def import_uncategorized(import_id: int, account_id: int) -> list[dict[str, Any]]:
    """As transações desta importação que nenhuma regra categorizou (a API não filtra por
    importação, então filtra aqui, de 200 em 200)."""
    found: list[dict[str, Any]] = []
    offset = 0
    while offset < 1000:
        page = call(
            client().get,
            "/transactions",
            account_id=account_id,
            uncategorized=True,
            limit=200,
            offset=offset,
        )
        found += [t for t in page["items"] if t.get("import_id") == import_id]
        offset += 200
        if offset >= int(page["total"]):
            break
    return found


def import_followup(result: dict[str, Any]) -> None:
    """O que fazer logo depois de importar: categorizar o que faltou e criar regras para os
    próximos extratos, sem sair desta tela."""
    with st.container(border=True):
        head = st.container(horizontal=True, vertical_alignment="center")
        head.markdown(f"**Extrato importado:** {result['filename']}")
        if head.button("Concluir", icon=":material/check:", key="import-done"):
            st.session_state.pop("last_import", None)
            st.rerun()
        metric_grid(
            "import",
            [
                ("Importadas", str(result["imported_count"]), None),
                ("Já existiam", str(result["duplicate_count"]), None),
                ("Com erro", str(result["error_count"]), None),
            ],
            per_row=3,
        )
        if result["errors"]:
            st.dataframe(
                pd.DataFrame(
                    {
                        "Linha": [e["line"] for e in result["errors"]],
                        "Problema": [e["message"] for e in result["errors"]],
                    }
                ),
                hide_index=True,
                alt="Linhas do arquivo que não puderam ser lidas",
            )
        if not result["imported_count"]:
            st.caption("Nada novo neste arquivo: tudo já estava importado.")
            return
        linkable = call(client().get, "/planning/matches", month=selected_month())
        if linkable:
            hint = st.container(horizontal=True, vertical_alignment="center")
            hint.info(
                f"{len(linkable)} transação(ões) deste extrato parecem pagar contas de "
                f"{month_label(selected_month())}. Ligue em Meu mês para não contar duas vezes.",
                icon=":material/link:",
            )
            if hint.button("Revisar em Meu mês", key="import-matches"):
                st.switch_page(st.session_state["nav_pages"]["meu-mes"])
        start, end = selected_period()
        if moved := call(
            client().get, "/transactions/transfers/suggestions", start_date=start, end_date=end
        ):
            st.info(
                f"{len(moved)} par(es) parecem dinheiro entre as suas contas, como a fatura do "
                "cartão paga pela conta corrente. Marque em Extrato > Transações para não "
                "contar duas vezes.",
                icon=":material/swap_horiz:",
            )
        pending = import_uncategorized(result["id"], result["account_id"])
        if not pending:
            st.success(
                "Tudo categorizado pelas regras. Os números já estão no Painel.",
                icon=":material/task_alt:",
            )
        else:
            names = categories()
            st.markdown(
                f"**Faltam {len(pending)} sem categoria.** Escolha na coluna Categoria e salve. "
                "Quando o mesmo estabelecimento se repete, aparece uma sugestão de regra aqui "
                "embaixo."
            )
            shown = pd.DataFrame(
                {
                    "Descrição": [t["description"] for t in pending],
                    "Valor": [brl(t["amount"]) for t in pending],
                    "Data": [dt.date.fromisoformat(t["date"]).strftime("%d/%m") for t in pending],
                    "Categoria": ["Sem categoria"] * len(pending),
                }
            )
            category_table(shown, [t["id"] for t in pending], names, "import")
            with st.popover("Criar uma regra", icon=":material/rule:"):
                rule_form(names)
        suggestions_block("import", quiet=True)


def suggestions_block(prefix: str, quiet: bool = False) -> None:
    """Regras sugeridas a partir das categorizações à mão; `quiet` some quando não há."""
    suggestions = call(client().get, "/rules/suggestions")
    if not suggestions:
        if not quiet:
            st.caption(
                "Sem sugestões por enquanto. Elas aparecem quando você categoriza à mão o "
                "mesmo estabelecimento 2 ou mais vezes."
            )
        return
    if quiet:
        st.markdown("**Regras sugeridas** · valem para os próximos extratos")
    for index, suggestion in enumerate(suggestions):
        with st.container(border=True):
            st.markdown(
                f"**{suggestion['pattern']}** → {suggestion['category_name']} "
                f"({suggestion['occurrences']} transações)"
            )
            st.caption("Exemplos: " + ", ".join(suggestion["examples"]))
            if can_edit() and st.button(
                "Criar regra e recategorizar", key=f"{prefix}-accept-{index}"
            ):
                payload = {k: suggestion[k] for k in ("pattern", "match_type", "category_id")}
                call(client().post, "/rules", payload)
                updated = call(client().post, "/transactions/recategorize")
                # aviso fixo do topo: continua depois de recarregar (a sugestão some da lista)
                st.session_state["notice"] = (
                    f"Regra criada; {updated['updated']} transações atualizadas."
                )
                st.rerun()


FORMAT_LABEL = {
    "nubank_account_csv": "Nubank conta (CSV)",
    "nubank_card_csv": "Nubank fatura (CSV)",
    "generic_csv": "CSV genérico",
    "ofx": "OFX",
}
MATCH_LABEL = {
    "word": "palavra inteira",
    "contains": "contém",
    "starts_with": "começa com",
    "exact": "igual a",
}


def statement_when(record: dict[str, Any]) -> str:
    moment = dt.datetime.fromisoformat(record["created_at"].replace("Z", "+00:00"))
    return moment.astimezone(BRASILIA).strftime("%d/%m/%Y %H:%M")


def rules_section() -> None:
    st.subheader("Sugestões")
    suggestions_block("rules")

    st.subheader("Testar uma descrição")
    with st.form("rule-test"):
        description = st.text_input("Descrição", value="UBER *TRIP")
        amount = st.number_input("Valor (negativo para despesa)", value=-25.0, step=1.0)
        if st.form_submit_button("Testar"):
            result = call(
                client().post, "/rules/test", {"description": description, "amount": amount}
            )
            if result["matched"]:
                st.success(f"Categoria: {categories().get(result['category_id'], '?')}")
            else:
                st.info("Nenhuma regra se aplica.")

    rules = call(client().get, "/rules")
    names = categories()
    head = st.container(horizontal=True, vertical_alignment="bottom")
    head.subheader(f"Regras atuais ({len(rules)})")
    if can_edit():
        with head.popover("Nova regra", icon=":material/add:"):
            rule_form(names)
    if not rules:
        st.caption("Nenhuma regra ainda.")
        return
    table(
        pd.DataFrame(
            {
                "Padrão": [r["pattern"] for r in rules],
                "Tipo": [MATCH_LABEL.get(r["match_type"], r["match_type"]) for r in rules],
                "Categoria": [names.get(r["category_id"]) for r in rules],
                "Prioridade": [r["priority"] for r in rules],
            }
        ),
        wide="Padrão",
        alt="Regras de categorização, na ordem em que são aplicadas",
    )
    if not can_edit():
        return
    with st.expander("Remover uma regra"):
        labels = {
            r["id"]: f"{r['pattern']} → {names.get(r['category_id'], '?')}"
            for r in rules
            if "id" in r
        }
        target = st.selectbox("Regra", list(labels), format_func=labels.__getitem__)
        if st.button("Remover", icon=":material/delete:", disabled=target is None):
            call(client().delete, f"/rules/{target}")
            st.toast("Regra removida")
            st.rerun()


def rule_form(names: dict[int, str]) -> None:
    with st.form("rule-new", border=False):
        pattern = st.text_input("Texto na descrição", placeholder="Ex.: uber")
        match_type = st.selectbox(
            "Como comparar", list(MATCH_LABEL.keys()), format_func=MATCH_LABEL.__getitem__
        )
        left, right = st.columns(2)
        category = (
            left.selectbox("Categoria", list(names), format_func=names.__getitem__)
            if names
            else None
        )
        new_name = right.text_input(
            "Ou crie uma categoria" if names else "Categoria",
            placeholder="Ex.: Pets",
            key="rule-new-category",
        )
        priority = st.number_input(
            "Prioridade",
            min_value=0,
            value=0,
            step=1,
            help="Maior vence quando duas regras servem.",
        )
        recategorize = st.checkbox("Aplicar já nas transações sem categoria", value=True)
        if st.form_submit_button("Criar regra", type="primary", width="stretch"):
            if not pattern.strip():
                st.error("Escreva o texto que a descrição deve ter.")
                return
            if new_name.strip():
                category = create_category(new_name, "expense")
            if category is None:
                st.error("Escolha ou crie uma categoria.")
                return
            call(
                client().post,
                "/rules",
                {
                    "pattern": pattern.strip(),
                    "match_type": match_type,
                    "category_id": category,
                    "priority": int(priority),
                },
            )
            if recategorize:
                updated = call(client().post, "/transactions/recategorize")
                st.toast(f"Regra criada; {updated['updated']} transações atualizadas")
            else:
                st.toast("Regra criada")
            st.rerun()


def export_page() -> None:
    dashboard()  # o endereço antigo /exportar abre o Painel, onde fica "Baixar relatório"


def export_section(start: dt.date, end: dt.date, account_id: int | None) -> None:
    """Relatório do período escolhido no Painel, em Excel e PDF."""
    params = {"start_date": start, "end_date": end, "account_id": account_id}
    name = f"fintrack-relatorio-{start}_{end}"
    st.caption(f"Período do Painel: {start:%d/%m/%Y} a {end:%d/%m/%Y}.")
    if st.button("Gerar arquivos", type="primary", width="stretch"):
        st.session_state["export"] = {
            "xlsx": call(client().download, "/reports/export", format="xlsx", **params),
            "pdf": call(client().download, "/reports/export", format="pdf", **params),
            "name": name,
        }
    files = st.session_state.get("export")
    if files and files["name"] == name:  # arquivos de outro período não servem
        left, right = st.columns(2)
        left.download_button(
            "Baixar Excel",
            files["xlsx"],
            file_name=f"{files['name']}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
        )
        right.download_button(
            "Baixar PDF",
            files["pdf"],
            file_name=f"{files['name']}.pdf",
            mime="application/pdf",
            width="stretch",
        )


# ------------------------------------------------------------------ planejamento

MONTH_NAMES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
STATUS_TEXT = {"pending": "Pendente", "paid": "Pago"}


def month_label(month: str) -> str:
    year, number = month.split("-")
    return f"{MONTH_NAMES[int(number) - 1]}/{year}"


def short_month(month: str) -> str:
    """'2026-01' -> 'jan/26': cabe deitado no eixo dos gráficos, mesmo no celular."""
    year, number = month.split("-")[:2]
    return f"{MONTH_NAMES[int(number) - 1]}/{year[2:]}"


def money(value: float | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def entry_label(entry: dict[str, Any]) -> str:
    parts = [entry["description"]]
    if entry.get("person"):
        parts.append(entry["person"])
    if entry.get("installment_label"):
        parts.append(entry["installment_label"])
    parts.append(brl(entry["actual_amount"] or entry["expected_amount"]))
    return " · ".join(parts)


def salary_note(data: dict[str, Any]) -> str:
    members = data.get("salary_by_member") or []
    if len(members) > 1:
        return " + ".join(f"{m['full_name']} {brl(m['amount'])}" for m in members)
    return f"salário fixo {brl(data['salary'])}"


def income_note(data: dict[str, Any]) -> str:
    """De onde vem a renda do mês: salário fixo, receitas extras e o extrato avulso."""
    parts = [salary_note(data)]
    if float(data.get("extra_income", 0)):
        parts.append(f"extras {brl(data['extra_income'])}")
    if float(data.get("statement_income", 0)):
        parts.append(f"extrato {brl(data['statement_income'])}")
    text = " + ".join(parts)
    return text[0].upper() + text[1:]


def expenses_note(data: dict[str, Any]) -> str | None:
    if not float(data.get("statement_expenses", 0)):
        return None
    count = int(data.get("statement_count", 0))
    return f"Inclui {brl(data['statement_expenses'])} do extrato ({count} transações avulsas)"


def entries_frame(entries: list[dict[str, Any]], receivable: bool = False) -> pd.DataFrame:
    """O que importa primeiro (cabe na tela do celular); os detalhes depois."""
    rows = []
    for e in entries:
        due = dt.date.fromisoformat(e["due_date"]).strftime("%d/%m")
        if receivable:
            row = {
                "Pessoa": e.get("person") or "",
                "Valor": brl(e["expected_amount"]),
                "Parcela": e.get("installment_label") or "",
                "Descrição": e["description"],
                "Vencimento": due,
            }
        else:
            row = {
                "Descrição": e["description"],
                "Valor": brl(e["actual_amount"] or e["expected_amount"]),
                # lista de um item: vira um selo colorido na tabela (status_badges)
                "Status": [STATUS_TEXT[e["status"]]],
                "Vencimento": due,
                "Parcela": e.get("installment_label") or "",
                "Pessoa": e.get("person") or "",
                "Previsto": brl(e["expected_amount"]),
            }
        rows.append(row)
    frame = pd.DataFrame(rows)
    if (authors := author_column(entries)) is not None:
        frame["Lançado por"] = authors
    return frame


def planning_page() -> None:
    head = st.container(horizontal=True, vertical_alignment="bottom")
    head.header("Meu mês")
    add_button(head)  # quem só lê não tem onde lançar
    st.caption(
        "Tudo do mês num lugar só: salário, contas e parcelas, receitas extras, o que outras "
        "pessoas devem a você e os gastos que vieram do extrato."
    )
    api = client()
    month = selected_month()
    data = call(api.get, "/planning/summary", month=month)
    months = data["available_months"]
    st.caption(
        f":material/calendar_month: {month_label(month)} · troque em **Mês**, no menu lateral"
    )

    metric_grid(
        "plan",
        [
            ("Renda do mês", brl_whole(data["total_income"]), income_note(data)),
            ("Despesas do mês", brl_whole(data["expenses_total"]), expenses_note(data)),
            ("Saldo atual", brl_whole(data["current_balance"]), "Renda - despesas"),
            (
                "Receitas extras",
                brl_whole(data.get("extra_income", 0)),
                "Freelas e extras: contam só neste mês",
            ),
            (
                "A receber",
                brl_whole(data["receivables_total"]),
                "Valores que outras pessoas devem a você",
            ),
            (
                "Previsão de sobra",
                brl_whole(data["forecast_surplus"]),
                "Renda + a receber - todas as contas previstas",
            ),
        ],
        per_row=3,
    )
    st.caption(
        f"{percent(data['committed_percentage'])} da renda (com o a receber) comprometida · "
        f"{brl(data['expenses_pending'])} em contas ainda pendentes"
    )

    salary_section(month)
    first = dt.date.fromisoformat(f"{month}-01")
    last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    bill_warnings_section(first, last, "plan")
    matches_section(month)

    # todos os lançamentos do mês, pagos ou não: as entradas e a correção usam esta lista
    entries = list(call(api.get, "/planning/entries", month=month))
    incomes = [e for e in entries if e["kind"] == "income"]
    expenses_tab, incomes_tab, receivables_tab, balance_tab = st.tabs(
        [
            f"Despesas ({len(data['expenses'])})",
            f"Receitas extras ({len(incomes)})",
            f"A receber ({len(data['receivables'])})",
            "Evolução do saldo",
        ]
    )
    with expenses_tab:
        expenses_section(data)
    with incomes_tab:
        incomes_section(incomes, data)
    with receivables_tab:
        receivables_section(data)
    with balance_tab:
        balance_section(data, month)

    if can_edit():
        entry_fix_section(entries)
        sheet_import_section(expanded=not months)  # sem nada lançado, a planilha é o atalho


def matches_section(month: str) -> None:
    """Contas do mês que o extrato parece ter pago: ligar evita contar o gasto duas vezes.

    O lugar fica sempre ocupado (vazio quando não há o que ligar): assim as seções abaixo
    não mudam de posição quando ele some."""
    box = st.container(key="matches")
    if not can_edit():
        return
    found = call(client().get, "/planning/matches", month=month)
    if not found:
        return
    with box.container(border=True):
        st.markdown(f"**O extrato parece ter pago {len(found)} conta(s) deste mês**")
        st.caption(
            "Ligar marca a conta como paga com o valor do extrato, e o mesmo gasto não conta "
            "duas vezes. O que não for ligado continua como gasto avulso."
        )
        # o que importa primeiro, para caber na tela do celular: qual conta e quanto
        bills = [m["entry_description"] for m in found if m.get("card_bill")]
        if bills:
            st.caption(
                ":material/warning: "
                + ", ".join(f"**{b}**" for b in bills)
                + " parece a fatura do cartão, e as compras do cartão já estão no sistema: "
                "ligar faria o mesmo gasto contar duas vezes. Ficou desmarcado; no Extrato, "
                "marque o pagamento como transferência."
            )
        frame = pd.DataFrame(
            {
                "Ligar": [not m.get("card_bill") for m in found],
                "Conta do mês": [m["entry_description"] for m in found],
                "Valor": [brl(abs(float(m["transaction_amount"]))) for m in found],
                "Do extrato": [
                    f"{dt.date.fromisoformat(m['transaction_date']).strftime('%d/%m')} · "
                    f"{m['transaction_description']}"
                    for m in found
                ],
                "Previsto": [brl(m["entry_amount"]) for m in found],
                "Por quê": [m["reason"] for m in found],
            }
        )
        ids = [(m["transaction_id"], m["entry_id"]) for m in found]
        edited = st.data_editor(
            frame,
            hide_index=True,
            width="stretch",
            disabled=[c for c in frame.columns if c != "Ligar"],
            key="matches-" + hashlib.sha256(str(ids).encode()).hexdigest()[:12],
            column_config={
                "Ligar": st.column_config.CheckboxColumn("Ligar", width="small"),
                "Conta do mês": st.column_config.TextColumn(width=120),
                "Valor": st.column_config.TextColumn(width=100),
                "Do extrato": MEDIUM,
            },
        )
        chosen = [ids[i] for i in range(len(found)) if bool(edited["Ligar"].iloc[i])]
        if st.button(
            f"Ligar {len(chosen)} conta(s)",
            type="primary",
            icon=":material/link:",
            disabled=not chosen,
            key="matches-accept",
        ):
            pairs = [{"transaction_id": t, "entry_id": e} for t, e in chosen]
            call(client().post, "/planning/matches", {"pairs": pairs})
            st.toast(f"{len(chosen)} conta(s) ligada(s) ao extrato")
            st.rerun()


def expenses_section(data: dict[str, Any]) -> None:
    if not data["expenses"]:
        st.info("Nenhuma despesa lançada neste mês.")
        return
    frame = entries_frame(data["expenses"])
    badges = status_badges(
        [STATUS_TEXT["paid"], STATUS_TEXT["pending"]],
        # o selo tem sempre texto branco: os tons do modo claro, mais escuros,
        # passam de 4,5:1 nos dois modos (os do escuro davam 2:1)
        [theme_color("greenColor", "light"), theme_color("orangeColor", "light")],
    )
    if not can_edit():
        table(
            frame, alt="Despesas do mês, com valor, status e vencimento", extra={"Status": badges}
        )
        return
    ids = [e["id"] for e in data["expenses"]]
    # com os status na chave, salvar recria a tabela limpa (sem a edição antiga por cima)
    signature = str([ids, [e["status"] for e in data["expenses"]]])
    edited = st.data_editor(
        frame,
        hide_index=True,
        width="stretch",
        disabled=[c for c in frame.columns if c != "Status"],
        key="plan-editor-" + hashlib.sha256(signature.encode()).hexdigest()[:12],
        column_config={
            c: MEDIUM if c == "Descrição" else MONEY if c in MONEY_COLUMNS else SMALL
            for c in frame.columns
        }
        | {
            "Status": st.column_config.MultiselectColumn(
                "Status",
                options=[STATUS_TEXT["paid"], STATUS_TEXT["pending"]],
                color=[theme_color("greenColor", "light"), theme_color("orangeColor", "light")],
                width="small",
                help="Clique e escolha Pago ou Pendente.",
            )
        },
    )
    changes = formatting.status_changes(list(frame["Status"]), list(edited["Status"]))
    if changes and st.button(
        f"Salvar {len(changes)} status", type="primary", icon=":material/save:", key="plan-save"
    ):
        by_text = {text: key for key, text in STATUS_TEXT.items()}
        for row, text in changes.items():
            call(client().patch, f"/planning/entries/{ids[row]}", {"status": by_text[text]})
        st.toast(f"{len(changes)} status atualizado(s)")
        st.rerun()
    with (
        st.expander("Paguei um valor diferente do previsto"),
        st.form("plan-status", border=False),
    ):
        by_label = {entry_label(e): e for e in data["expenses"]}
        chosen = st.selectbox("Lançamento", list(by_label))
        actual = st.number_input(
            "Valor real pago", min_value=0.0, value=None, step=0.01, format="%.2f"
        )
        if st.form_submit_button("Marcar como pago com este valor"):
            payload: dict[str, Any] = {"status": "paid"}
            if actual:
                payload["actual_amount"] = money(actual)
            call(client().patch, f"/planning/entries/{by_label[chosen]['id']}", payload)
            st.toast("Marcado como pago")
            st.rerun()


def incomes_section(incomes: list[dict[str, Any]], data: dict[str, Any]) -> None:
    """Receitas extras do mês (freelas, bicos, vendas): somam só no mês em que entram.

    O salário fixo fica à parte, no topo da página, e vale para os meses seguintes."""
    head = st.container(horizontal=True, vertical_alignment="center")
    head.caption(
        f"Total: **{brl(data.get('extra_income', 0))}**. Diferente do salário fixo, cada "
        "receita extra conta só no mês em que entra."
    )
    add_button(head, kind="income", key="add-open-extra", label="Nova receita extra")
    if not incomes:
        st.info("Nenhuma receita extra neste mês.")
        return
    table(entries_frame(incomes), alt="Receitas extras do mês, com valor, status e data")


ENTRY_KIND_TEXT = {"expense": "Despesa", "income": "Receita extra", "receivable": "A receber"}
RECEIVED_TEXT = {"pending": "Pendente", "paid": "Recebido"}


def entry_fix_section(entries: list[dict[str, Any]]) -> None:
    """Corrigir qualquer campo de um lançamento do mês, ou excluí-lo (só esta parcela ou
    a compra toda)."""
    panel = st.expander(
        "Corrigir ou excluir um lançamento",
        icon=":material/edit:",
        key="entry-fix-panel",
        on_change="rerun",
    )
    with panel:
        if not panel.open:  # fechado: nem busca as categorias
            return
        if not entries:
            st.caption("Nada lançado neste mês.")
            return
        by_id = {e["id"]: e for e in entries}
        restore_choice("entry-fix", list(by_id))
        target = st.selectbox(
            "Lançamento",
            list(by_id),
            format_func=lambda i: f"{ENTRY_KIND_TEXT[by_id[i]['kind']]} · {entry_label(by_id[i])}",
            key="entry-fix",
        )
        entry = by_id[target]
        receivable = entry["kind"] == "receivable"
        cats = {
            c["id"]: c["name"]
            for c in call(client().get, "/categories")
            if c.get("kind") == ("income" if entry["kind"] == "income" else "expense")
        }
        status_text = RECEIVED_TEXT if receivable or entry["kind"] == "income" else STATUS_TEXT
        with st.form(f"entry-fix-{target}", border=False):
            description = st.text_input("Descrição", value=entry["description"])
            left, right = st.columns(2)
            due = left.date_input(
                "Data", value=dt.date.fromisoformat(entry["due_date"]), format="DD/MM/YYYY"
            )
            expected = right.number_input(
                "Valor previsto (R$)",
                min_value=0.01,
                value=float(entry["expected_amount"]),
                step=1.0,
            )
            left, right = st.columns(2)
            status = left.segmented_control(
                "Status",
                list(status_text),
                format_func=status_text.__getitem__,
                default=entry["status"],
                required=True,
            )
            actual = right.number_input(
                "Valor real (R$)",
                min_value=0.0,
                value=float(entry["actual_amount"]) if entry.get("actual_amount") else None,
                step=1.0,
                help="Voltar para Pendente desfaz o pagamento e apaga o valor real.",
            )
            person = st.text_input(
                "Pessoa" + (" (quem vai pagar)" if receivable else ""),
                value=entry.get("person") or "",
            )
            category: int | None = None
            if not receivable:
                options: list[int | None] = [None, *cats]
                current = entry.get("category_id")
                category = st.selectbox(
                    "Categoria",
                    options,
                    index=options.index(current) if current in options else 0,
                    format_func=lambda c: "Sem categoria" if c is None else cats[c],
                )
            notes = st.text_area("Observações", value=entry.get("notes") or "", height=68)
            saved = st.form_submit_button("Salvar correção", type="primary", icon=":material/save:")
        # fora do form e sem sair da função: a parte de excluir aparece sempre
        if saved:
            if not description.strip():
                st.error("A descrição não pode ficar vazia.")
            elif receivable and not person.strip():
                st.error("Valores a receber precisam da pessoa que vai pagar.")
            elif changes := formatting.entry_changes(
                entry,
                description=description,
                due_date=due,
                expected=expected,
                actual=actual or None,
                person=person,
                category_id=category,
                status=str(status),
                notes=notes,
            ):
                call(client().patch, f"/planning/entries/{target}", changes)
                keep_choice("entry-fix", target)
                st.toast("Lançamento corrigido")
                st.rerun()
        st.divider()
        whole = False
        if entry.get("series_id") and int(entry.get("installment_total") or 1) > 1:
            whole = (
                st.segmented_control(
                    "O que excluir",
                    ["Só esta parcela", "Todas as parcelas desta compra"],
                    default="Só esta parcela",
                    required=True,
                    key=f"entry-delete-scope-{target}",
                )
                == "Todas as parcelas desta compra"
            )
        sure = st.checkbox(
            f"Quero excluir: {entry_label(entry)}" + (" e as outras parcelas" if whole else ""),
            key=f"entry-delete-sure-{target}-{whole}",  # trocar o escopo pede confirmar de novo
        )
        if st.button("Excluir lançamento", icon=":material/delete:", disabled=not sure):
            call(
                client().delete,
                f"/planning/entries/{target}",
                **({"whole_series": "true"} if whole else {}),
            )
            st.toast("Parcelas excluídas" if whole else "Lançamento excluído")
            st.rerun()


def receivables_section(data: dict[str, Any]) -> None:
    left, right = st.columns([3, 2], gap="large")
    with left:
        if not data["receivables"]:
            st.info("Nenhum valor pendente.")
        else:
            table(entries_frame(data["receivables"], receivable=True), wide="Descrição")
        if data["receivables"] and can_edit():
            with st.form("plan-received"):
                by_label = {entry_label(r): r for r in data["receivables"]}
                chosen = st.selectbox("Valor a receber", list(by_label))
                if st.form_submit_button("Marcar como recebido"):
                    call(
                        client().patch,
                        f"/planning/entries/{by_label[chosen]['id']}",
                        {"status": "paid"},
                    )
                    st.toast("Marcado como recebido")
                    st.rerun()
    with right:
        st.markdown("**Total por pessoa**")
        if not data["receivables_by_person"]:
            st.info("Nada pendente.")
        else:
            st.dataframe(
                pd.DataFrame(
                    {"Pessoa": p["person"], "Total": brl(p["total"])}
                    for p in data["receivables_by_person"]
                ),
                hide_index=True,
                width="stretch",
            )


def balance_section(data: dict[str, Any], month: str) -> None:
    # sem salário fixo, os meses futuros só têm as parcelas lançadas e ficariam negativos à
    # toa; com ele, a previsão dos próximos meses faz sentido
    evolution = data["balance_evolution"]
    if not float(data["salary"]):
        evolution = [m for m in evolution if m["month"] <= month]
    if not evolution:
        st.caption("Sem meses para mostrar.")
    else:
        frame = pd.DataFrame(
            {
                "mes": [short_month(m["month"]) for m in evolution],
                "saldo": [float(m["balance"]) for m in evolution],
                "saldo_txt": [brl(m["balance"]) for m in evolution],
            }
        )
        st.echarts_chart(
            charts.balance_line(frame, theme_color("greenColor"), theme_color("redColor")),
            height=300,
            key="grafico-saldo",
            alt=f"Saldo mês a mês, de {frame['mes'].iloc[0]} a {frame['mes'].iloc[-1]}",
        )


def sheet_import_summary(result: dict[str, Any], workspace: str) -> list[str]:
    """O que a planilha traz de novo, em frases curtas para a prévia."""
    kinds = [
        (result["expenses"], "despesa(s)", result["expenses_total"]),
        (result["incomes"], "entrada(s)", result["incomes_total"]),
        (result["receivables"], "a receber", result["receivables_total"]),
    ]
    found = ", ".join(f"{count} {label} ({brl(total)})" for count, label, total in kinds if count)
    first, last = result["first_due_date"][:7], result["last_due_date"][:7]
    lines = [
        f"**{result['new_entries']} lançamento(s) novo(s)** no workspace **{workspace}**: {found}",
        f"De {month_label(first)} a {month_label(last)}"
        if first != last
        else f"Em {month_label(first)}",
    ]
    if result["people"]:
        lines.append("Pessoas: " + ", ".join(result["people"]))
    if result["duplicates"]:
        lines.append(f"{result['duplicates']} linha(s) já estavam no planejamento e ficam de fora")
    return lines


def sheet_preview(name: str, content: bytes) -> dict[str, Any]:
    """Prévia da planilha, pedida uma vez por arquivo e workspace (o Streamlit roda a
    página de novo a cada clique, e cada prévia conta no limite de importações)."""
    key = (st.session_state.get("workspace_id"), hashlib.sha256(content).hexdigest())
    cached = st.session_state.get("sheet-preview")
    if cached is None or cached[0] != key:
        cached = (key, call(client().import_planning, name, content, dry_run=True))
        st.session_state["sheet-preview"] = cached
    result: dict[str, Any] = cached[1]
    return result


TEMPLATE_FILE = "modelo-planejamento-fintrack.xlsx"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@st.cache_data(ttl=3600, show_spinner=False)
def template_bytes() -> bytes:
    """O modelo da API (igual para todos), baixado só quando alguém clica."""
    return bytes(client().download("/planning/import/template"))


def sheet_import_section(expanded: bool) -> None:
    """Planilha do Dashboard Financeiro: prévia, gravação só no clique e desfazer."""
    with st.expander("Importar planilha do Google Sheets", expanded=expanded):
        st.caption(
            "Comece pelo modelo: ele já vem com as abas Lançamentos e A_Receber, os "
            "cabeçalhos certos e uma aba de instruções com exemplos. Uma linha por parcela. "
            "No Google Sheets: Arquivo > Fazer download > Microsoft Excel (.xlsx). Reenviar "
            "a planilha não duplica nada, e o arquivo não fica guardado."
        )
        st.download_button(
            "Baixar modelo de planilha",
            data=template_bytes,
            file_name=TEMPLATE_FILE,
            mime=XLSX_MIME,
            icon=":material/download:",
            on_click="ignore",
        )
        if is_demo():
            st.info("A conta demo é pública: crie uma conta para importar a sua planilha.")
            return
        sheet_upload()
        sheet_history()


def sheet_upload() -> None:
    """Envio da planilha: primeiro a prévia, e só o clique grava."""
    version = st.session_state.get("sheet-version", 0)
    uploaded = st.file_uploader("Planilha (.xlsx)", type=["xlsx"], key=f"sheet-{version}")
    if uploaded is None:
        return
    content = uploaded.getvalue()
    result = sheet_preview(uploaded.name, content)
    if result["error_count"]:
        st.error(
            f"{result['error_count']} linha(s) com erro. Nada foi importado: corrija a "
            "planilha e envie de novo."
        )
        st.dataframe(
            pd.DataFrame(
                {"Aba": e["sheet"], "Linha": e["line"], "Erro": e["message"]}
                for e in result["errors"]
            ),
            hide_index=True,
            width="stretch",
        )
        if result["error_count"] > len(result["errors"]):
            st.caption(f"Mostrando as primeiras {len(result['errors'])}.")
        return
    if not result["new_entries"]:
        st.info(
            f"Nada novo: as {result['duplicates']} linha(s) da planilha já estão no planejamento."
            if result["duplicates"]
            else "A planilha não tem linhas preenchidas nas abas Lançamentos e A_Receber."
        )
        return
    workspace = current_workspace()["name"]
    st.markdown("\n".join(f"- {line}" for line in sheet_import_summary(result, workspace)))
    for warning in result["warnings"]:
        st.warning(warning)
    if st.button(f"Importar {result['new_entries']} lançamento(s)", type="primary"):
        done = call(client().import_planning, uploaded.name, content, dry_run=False)
        st.session_state["sheet-version"] = version + 1  # esvazia o campo do arquivo
        st.session_state.pop("sheet-preview", None)
        st.session_state["notice"] = (
            f"Planilha importada: {done['new_entries']} lançamento(s) novo(s) em {workspace}."
        )
        st.rerun()


def import_when(record: dict[str, Any]) -> str:
    """Data e hora da importação no horário de Brasília."""
    moment = dt.datetime.fromisoformat(record["created_at"]).astimezone(BRASILIA)
    return moment.strftime("%d/%m/%Y %H:%M")


def import_entries(record: dict[str, Any]) -> str:
    """Quantos lançamentos a importação criou (e quantos ainda existem, se mudou)."""
    left, total = record["remaining_entries"], record["entry_count"]
    return str(total) if left == total else f"{left} de {total}"


def import_period(record: dict[str, Any]) -> str:
    first, last = record["first_due_date"], record["last_due_date"]
    if not first or not last:
        return ""
    first, last = month_label(first[:7]), month_label(last[:7])
    return first if first == last else f"{first} a {last}"


def sheet_history() -> None:
    """Importações feitas neste workspace; desfazer apaga o que ela criou, após confirmar."""
    records: list[dict[str, Any]] = call(client().get, "/planning/imports")
    if not records:
        return
    st.markdown("**Importações feitas**")
    st.dataframe(
        pd.DataFrame(
            {
                "Quando": import_when(r),
                "Lançamentos": import_entries(r),
                "Período": import_period(r),
                "Por": r["created_by_name"] or "(saiu do app)",
            }
            for r in records
        ),
        hide_index=True,
        width="stretch",
    )
    by_id = {r["id"]: r for r in records}
    chosen = st.selectbox(
        "Importação para desfazer",
        list(by_id),
        format_func=lambda i: f"{import_when(by_id[i])} · {import_entries(by_id[i])} lançamento(s)",
        key="sheet-undo-choice",
    )
    record = by_id[chosen]
    if st.session_state.get("sheet-undo") != record["id"]:
        if st.button("Desfazer esta importação", key="sheet-undo-ask"):
            st.session_state["sheet-undo"] = record["id"]
            st.rerun()
        return
    st.warning(
        f"Isso apaga os {record['remaining_entries']} lançamento(s) criados por essa "
        "importação, inclusive os já marcados como pagos ou recebidos. Os lançados à mão "
        "não mudam. Não dá para voltar atrás (mas você pode importar a planilha de novo)."
    )
    confirm, cancel = st.columns(2)
    if confirm.button("Sim, desfazer", type="primary", key="sheet-undo-yes"):
        done = call(client().delete, f"/planning/imports/{record['id']}")
        st.session_state.pop("sheet-undo", None)
        st.session_state.pop("sheet-preview", None)  # as duplicatas da prévia mudaram
        st.session_state["notice"] = (
            f"Importação desfeita: {done['deleted_entries']} lançamento(s) apagado(s)."
        )
        st.rerun()
    if cancel.button("Cancelar", key="sheet-undo-no"):
        st.session_state.pop("sheet-undo", None)
        st.rerun()


def salary_section(month: str) -> None:
    status = call(client().get, "/planning/salary", month=month)
    current = status["current"]
    title = (
        f"Seu salário fixo: {brl(current['amount'])}"
        if current
        else "Seu salário fixo: não definido"
    )
    with st.expander(title, expanded=current is None and can_edit()):
        if current:
            st.caption(
                f"Pago todo dia {current['pay_day']}, valendo desde "
                f"{month_label(current['effective_from'])}."
            )
        if not can_edit():
            return
        st.caption(
            "Num workspace dividido, cada pessoa salva o próprio salário, e a renda do mês "
            "soma o de todos."
        )
        with st.form("plan-salary"):
            c1, c2 = st.columns([2, 1])
            amount = c1.number_input(
                "Valor do salário",
                min_value=0.0,
                value=float(current["amount"]) if current else None,
                step=100.0,
                format="%.2f",
            )
            pay_day = c2.number_input(
                "Dia do pagamento",
                min_value=1,
                max_value=31,
                value=current["pay_day"] if current else 5,
            )
            st.caption(
                f"Vale para {month_label(month)} e os meses seguintes, até você mudar de novo. "
                "Os meses anteriores não mudam. Para parar, salve R$ 0,00."
            )
            if st.form_submit_button(f"Salvar a partir de {month_label(month)}", type="primary"):
                call(
                    client().put,
                    "/planning/salary",
                    {
                        "amount": money(amount or 0.0),
                        "pay_day": int(pay_day),
                        "effective_from": month,
                    },
                )
                st.toast("Salário salvo")
                st.rerun()


KIND_TEXT = {"expense": "Despesa", "income": "Receita"}
PAID_TEXT = {
    "expense": {"paid": "Pago", "pending": "A pagar"},
    "income": {"paid": "Recebido", "pending": "A receber"},
}


def entry_form(kind_default: str = "expense") -> None:
    """Despesa ou receita do mês, num formulário só: paga ou pendente, parcelada ou não.

    O que já foi pago de uma conta também vira transação (ligada ao lançamento), para
    aparecer no Painel sem contar duas vezes no mês."""
    kind = str(
        st.segmented_control(
            "Tipo",
            list(KIND_TEXT),
            format_func=KIND_TEXT.__getitem__,
            default=kind_default,
            required=True,
            key=f"add-kind-{kind_default}",
        )
    )
    left, right = st.columns(2, vertical_alignment="bottom")
    status = str(
        left.segmented_control(
            "Situação",
            ["paid", "pending"],
            format_func=PAID_TEXT[kind].__getitem__,
            default="paid",
            required=True,
            key=f"add-status-{kind_default}",
        )
    )
    split = kind == "expense" and right.toggle("É parcelado?", key=f"add-split-{kind_default}")
    paid = status == "paid"
    names = {c["id"]: c["name"] for c in call(client().get, "/categories") if c["kind"] == kind}
    by_id = {a["id"]: a["name"] for a in accounts()} if paid else {}
    with st.form(f"add-entry-{kind}", clear_on_submit=True, border=False):
        description = st.text_input(
            "Descrição",
            placeholder="Ex.: Mercado, Aluguel..." if kind == "expense" else "Ex.: Freela de site",
        )
        left, right = st.columns(2)
        amount = left.number_input(
            "Valor de cada parcela (R$)" if split else "Valor (R$)",
            min_value=0.01,
            value=None,
            step=1.0,
            format="%.2f",
        )
        day = right.date_input(
            "Data" if paid else "Vencimento", value=default_day(), format="DD/MM/YYYY"
        )
        current = total = 1
        if split:
            left, right = st.columns(2)
            current = int(left.number_input("Parcela atual", min_value=1, max_value=120, value=1))
            total = int(
                right.number_input("Total de parcelas", min_value=2, max_value=120, value=2)
            )
        left, right = st.columns(2)
        category = left.selectbox(
            "Categoria",
            [None, *names],
            format_func=lambda c: "Sem categoria" if c is None else names[c],
        )
        new_category = right.text_input(
            "Ou crie uma categoria", placeholder="Ex.: Pets", key=f"add-new-category-{kind}"
        )
        account = None
        if by_id:
            account = st.selectbox(
                "De qual conta saiu" if kind == "expense" else "Em qual conta entrou",
                [*by_id, None],
                format_func=lambda a: "Não informar" if a is None else by_id[a],
                help="Com a conta, entra também no Extrato e no Painel.",
            )
        if not st.form_submit_button("Salvar", type="primary", width="stretch"):
            return
        if not description.strip() or not amount:
            st.error("Preencha a descrição e o valor.")
            return
        if current > total:
            st.error("A parcela atual não pode passar do total de parcelas.")
            return
        if new_category.strip():
            category = create_category(new_category, kind)
        created = call(
            client().post,
            "/planning/entries",
            {
                "kind": kind,
                "status": status,
                "due_date": day.isoformat(),
                "description": description.strip(),
                "category_id": category,
                "installment_current": current,
                "installment_total": total,
                "expected_amount": money(amount),
                "actual_amount": money(amount) if paid else None,
                "account_id": account,
            },
        )
        count = len(created["entries"])
        st.toast(f"{KIND_TEXT[kind]} salva" if count == 1 else f"Salvo: {count} parcelas criadas")
        st.rerun()


def receivable_form() -> None:
    with st.form("plan-new-receivable", clear_on_submit=True):
        c1, c2 = st.columns(2)
        due = c1.date_input("Data", value=default_day(), format="DD/MM/YYYY")
        promised = c2.date_input("Data prevista (opcional)", value=None, format="DD/MM/YYYY")
        c1, c2 = st.columns(2)
        person = c1.text_input("Pessoa", placeholder="Ex: Bruno")
        amount = c2.number_input("Valor da parcela", min_value=0.0, value=None, format="%.2f")
        description = st.text_input("Descrição", placeholder="Ex: Empréstimo, Freelance...")
        c1, c2 = st.columns(2)
        current = c1.number_input("Parcela atual", min_value=1, max_value=120, value=1)
        total = c2.number_input("Total de parcelas", min_value=1, max_value=120, value=1)
        if st.form_submit_button("Salvar", type="primary"):
            created = call(
                client().post,
                "/planning/entries",
                {
                    "kind": "receivable",
                    "due_date": due.isoformat(),
                    "expected_date": promised.isoformat() if promised else None,
                    "person": person or None,
                    "description": description or "A receber",
                    "expected_amount": money(amount) if amount else None,
                    "installment_current": int(current),
                    "installment_total": int(total),
                },
            )
            count = len(created["entries"])
            st.toast("Salvo!" if count == 1 else f"Salvo: {count} parcelas criadas")
            st.rerun()


# ------------------------------------------------------------------ membros


SETTINGS_SECTIONS = {
    "membros": "Membros",
    "cadastros": "Contas e categorias",
    "conta": "Minha conta",
}
ACCOUNT_TYPE = {
    "checking": "conta corrente",
    "savings": "poupança",
    "credit_card": "cartão de crédito",
    "cash": "dinheiro",
    "investment": "investimento",
}
KIND_LABEL = {"expense": "despesa", "income": "receita"}


def settings_page(section: str = "membros") -> None:
    st.header("Configurações")
    chosen = section_picker("secao", SETTINGS_SECTIONS, section)
    if chosen == "conta":
        account_section(st.session_state.get("user", {}))
    elif chosen == "cadastros":
        registry_section()
    else:
        members_section()


def registry_page() -> None:
    settings_page("cadastros")


def registry_section() -> None:
    """Contas (onde o dinheiro está) e categorias (para onde ele vai) do workspace."""
    st.subheader("Contas")
    account_list = accounts()
    if account_list:
        table(
            pd.DataFrame(
                {
                    "Conta": [a["name"] for a in account_list],
                    "Tipo": [ACCOUNT_TYPE.get(a["type"], a["type"]) for a in account_list],
                    "Saldo": [brl(a["balance"]) for a in account_list],
                }
            ),
            wide="Conta",
            alt="Contas do workspace com tipo e saldo",
        )
    else:
        st.caption("Nenhuma conta ainda. Crie a primeira para importar extratos.")
    if can_edit():
        account_form()
        if account_list:
            with st.expander("Remover uma conta"):
                names = {a["id"]: a["name"] for a in account_list}
                target = st.selectbox("Conta", list(names), format_func=names.__getitem__)
                st.caption("Remover a conta apaga as transações dela.")
                sure = st.checkbox("Confirmo", key="account-delete-sure")
                if st.button("Remover conta", icon=":material/delete:", disabled=not sure):
                    call(client().delete, f"/accounts/{target}")
                    st.toast("Conta removida")
                    st.rerun()

    st.subheader("Categorias")
    found = call(client().get, "/categories")
    if found:
        table(
            pd.DataFrame(
                {
                    "Categoria": [c["name"] for c in found],
                    "Tipo": [KIND_LABEL.get(c["kind"], c["kind"]) for c in found],
                }
            ),
            wide="Categoria",
            alt="Categorias de despesa e de receita",
        )
    if can_edit():
        with st.form("category-new", border=True):
            st.markdown("**Nova categoria**")
            left, right = st.columns(2, vertical_alignment="bottom")
            name = left.text_input("Nome", placeholder="Ex.: Pets", key="category-name")
            kind = right.selectbox(
                "Tipo", list(KIND_LABEL), format_func=KIND_LABEL.__getitem__, key="category-kind"
            )
            if st.form_submit_button("Criar categoria", icon=":material/add:"):
                if not name.strip():
                    st.error("Dê um nome para a categoria.")
                else:
                    call(client().post, "/categories", {"name": name.strip(), "kind": kind})
                    st.toast(f"Categoria {name.strip()} criada")
                    st.rerun()
        if found:
            with st.expander("Remover uma categoria"):
                names = {c["id"]: c["name"] for c in found}
                target = st.selectbox(
                    "Categoria", list(names), format_func=names.__getitem__, key="category-del"
                )
                st.caption("As transações dela ficam sem categoria.")
                if st.button("Remover categoria", icon=":material/delete:"):
                    call(client().delete, f"/categories/{target}")
                    st.toast("Categoria removida")
                    st.rerun()


def members_page() -> None:
    settings_page("membros")


def my_account_page() -> None:
    settings_page("conta")


def account_section(user: dict[str, Any]) -> None:
    with st.container(border=True):
        st.markdown(f"**{user.get('full_name', '')}**")
        st.caption(user.get("email", ""))
        if st.button("Sair", icon=":material/logout:"):
            via_google = st.session_state.get("via_google")
            end_session()
            if via_google:
                st.logout()  # apaga também o cookie do Google, senão entraria de novo
            st.rerun()
    notifications_section()
    st.caption(f"[Documentação da API]({api_url()}/docs) · {legal_links()}")
    # longe do "Sair", numa seção própria: apagar a conta não é um clique por engano
    delete_account_section(user)


def notifications_section() -> None:
    """Resumo diário por e-mail: contas a vencer, atrasadas e metas estouradas.

    O WhatsApp está pausado (veja app/services/whatsapp.py na API); `format_phone`, em
    formatting.py, fica pronto para o campo do número quando ele voltar.
    """
    with st.card("Avisos por e-mail", icon=":material/notifications:"):
        if is_demo():
            st.caption("A conta demo é pública e não recebe avisos por e-mail.")
            return
        api = client()
        current = call(api.get, "/users/me/notifications")
        st.caption(
            "Um resumo por volta das 8h, só nos dias em que há conta a vencer, conta "
            f"atrasada ou meta estourada. Vai para **{current['email']}**."
        )
        if not current["can_receive"]:
            st.info(
                "Por enquanto o envio está em modo de teste (projeto de portfólio): só o "
                "e-mail do dono do projeto recebe. A preferência fica salva mesmo assim.",
                icon=":material/science:",
            )
        with st.form("notifications"):
            enabled = st.toggle("Receber o resumo diário", value=current["email_enabled"])
            days = st.number_input(
                "Avisar das contas com quantos dias de antecedência",
                min_value=1,
                max_value=7,
                value=int(current["days_ahead"]),
                step=1,
            )
            if st.form_submit_button("Salvar avisos", type="primary"):
                call(
                    api.put,
                    "/users/me/notifications",
                    {"email_enabled": enabled, "days_ahead": int(days)},
                )
                st.session_state["notice"] = "Avisos ligados." if enabled else "Avisos desligados."
                st.rerun()
        ready = current["sending_configured"] and current["can_receive"]
        if not current["sending_configured"]:
            st.caption("O envio de e-mail ainda não foi ligado no servidor.")
        if st.button(
            "Mandar um e-mail de teste",
            icon=":material/send:",
            disabled=not ready,
            help="Manda agora o resumo com tudo o que está pendente, sem contar como aviso",
        ):
            result = call(api.post, "/users/me/notifications/test")
            st.success(
                f"Enviado para {result['to']}: {result['bills']} conta(s) e "
                f"{result['budgets']} meta(s). Olhe também a caixa de spam."
            )


def members_section() -> None:
    workspace = current_workspace()
    path = f"/workspaces/{workspace['id']}"
    my_role = workspace["role"]
    me = st.session_state.get("user", {}).get("id")
    st.caption(
        f"Workspace **{workspace['name']}** · seu papel: **{ROLE_LABEL[my_role]}**. "
        "Quem participa vê os dados do workspace; o papel decide o que cada um pode fazer."
    )
    members = call(client().get, f"{path}/members")
    table(
        pd.DataFrame(
            {
                "Nome": [m["full_name"] for m in members],
                "Papel": [ROLE_LABEL[m["role"]] for m in members],
                "E-mail": [m["email"] for m in members],
            }
        ),
        wide="Nome",
    )
    if is_demo():
        st.info(
            "A conta demo é pública: aqui dá para ver quem participa e com que papel, mas "
            "não convidar, mudar papéis ou alterar workspaces. Crie uma conta para testar "
            "os convites."
        )
        return
    below = [r for r in ("admin", "editor", "viewer") if ROLE_RANK[r] < ROLE_RANK[my_role]]
    if can("admin"):
        invite_section(path, below)
        manage_members_section(path, members, below, me)
    workspace_settings_section(workspace, members, me)
    new_workspace_section()


def invite_section(path: str, roles: list[str]) -> None:
    st.subheader("Convidar alguém")
    with st.form("invite", clear_on_submit=True):
        email = st.text_input("E-mail da pessoa")
        role = st.selectbox(
            "Papel",
            roles,
            index=roles.index("editor") if "editor" in roles else 0,
            format_func=ROLE_HELP.get,
        )
        if st.form_submit_button("Enviar convite", type="primary"):
            created = call(client().post, f"{path}/invites", {"email": email, "role": role})
            st.session_state["invite_link"] = {
                "path": path,
                "email": created["email"],
                "url": invite_url(created["token"]),
                "email_sent": created.get("email_sent", False),
                "email_note": created.get("email_note"),
            }
    link = st.session_state.get("invite_link")
    if link and link["path"] == path:
        rules = "Ele vale 7 dias, uma vez só, e só funciona entrando com esse e-mail."
        if link["email_sent"]:
            st.success(
                f"Convite enviado por e-mail para **{link['email']}**. {rules} "
                "Se a mensagem não chegar, mande o link abaixo."
            )
        else:
            st.success(f"Convite criado para **{link['email']}**. Mande este link: {rules}")
            if link["email_note"]:
                st.caption(f"Não foi por e-mail: {link['email_note']}.")
        st.code(link["url"], language=None)

    invites = call(client().get, f"{path}/invites")
    if not invites:
        return
    st.markdown("**Convites pendentes**")
    table(
        pd.DataFrame(
            {
                "E-mail": [i["email"] for i in invites],
                "Papel": [ROLE_LABEL[i["role"]] for i in invites],
                "Vale até": [
                    dt.datetime.fromisoformat(i["expires_at"]).strftime("%d/%m/%Y") for i in invites
                ],
            }
        ),
        wide="E-mail",
    )
    by_email = {i["email"]: i["id"] for i in invites}
    cols = st.columns([3, 1], vertical_alignment="bottom")
    chosen = cols[0].selectbox("Cancelar convite", list(by_email))
    if cols[1].button("Cancelar", width="stretch"):
        call(client().delete, f"{path}/invites/{by_email[chosen]}")
        st.toast("Convite cancelado: o link parou de valer")
        st.rerun()


def manage_members_section(
    path: str, members: list[dict[str, Any]], roles: list[str], me: int | None
) -> None:
    """Quem você pode mudar ou remover: só quem está abaixo do seu papel."""
    my_rank = ROLE_RANK[current_workspace()["role"]]
    editable = [m for m in members if m["user_id"] != me and ROLE_RANK[m["role"]] < my_rank]
    if not editable:
        return
    st.subheader("Gerenciar membros")
    by_name = {f"{m['full_name']} ({ROLE_LABEL[m['role']]})": m for m in editable}
    with st.form("member-role"):
        chosen = st.selectbox("Membro", list(by_name))
        role = st.selectbox("Novo papel", roles, format_func=ROLE_HELP.get)
        if st.form_submit_button("Mudar papel"):
            call(client().patch, f"{path}/members/{by_name[chosen]['user_id']}", {"role": role})
            st.toast("Papel atualizado")
            st.rerun()
    cols = st.columns([3, 1], vertical_alignment="bottom")
    removed = cols[0].selectbox("Remover do workspace", list(by_name))
    if cols[1].button("Remover", width="stretch"):
        call(client().delete, f"{path}/members/{by_name[removed]['user_id']}")
        st.toast("Membro removido")
        st.rerun()


def workspace_settings_section(
    workspace: dict[str, Any], members: list[dict[str, Any]], me: int | None
) -> None:
    path = f"/workspaces/{workspace['id']}"
    owner = workspace["role"] == "owner"
    st.subheader("Este workspace")
    if not workspace["is_default"] and st.button("Abrir este workspace ao entrar"):
        call(client().put, f"{path}/default")
        switch_workspace(workspace["id"], f"{workspace['name']} agora abre ao entrar.")
    if can("admin"):
        with st.form("workspace-rename"):
            name = st.text_input("Nome do workspace", value=workspace["name"], max_chars=60)
            if st.form_submit_button("Renomear"):
                call(client().patch, path, {"name": name})
                switch_workspace(workspace["id"], "Workspace renomeado.")
    if not owner:
        with st.expander("Sair do workspace"):
            st.caption("Você deixa de ver os dados dele. O que você lançou continua lá.")
            if st.button("Sair deste workspace", type="primary"):
                call(client().delete, f"{path}/members/{me}")
                switch_workspace(None, f"Você saiu do workspace {workspace['name']}.")
        return
    others = {m["full_name"]: m["user_id"] for m in members if m["user_id"] != me}
    if others:
        with st.expander("Passar a posse"):
            st.caption("A pessoa escolhida vira dona; você continua como admin.")
            new_owner = st.selectbox("Novo dono", list(others))
            if st.button("Passar a posse", type="primary"):
                call(client().post, f"{path}/transfer", {"user_id": others[new_owner]})
                switch_workspace(workspace["id"], f"{new_owner} agora é dono do workspace.")
    with st.expander("Excluir workspace"):
        if len(load_workspaces()) == 1:
            st.caption("É o seu único workspace: crie outro antes de excluir este.")
            return
        st.warning("Apaga o workspace e todos os dados dele, para todos os membros.")
        typed = st.text_input("Digite o nome do workspace para confirmar")
        if st.button(
            "Excluir workspace",
            type="primary",
            disabled=typed.strip() != workspace["name"],
        ):
            call(client().delete, path)
            switch_workspace(None, f"Workspace {workspace['name']} excluído.")


def new_workspace_section() -> None:
    with st.expander("Criar outro workspace"):
        st.caption(
            "Um ambiente separado, com contas, categorias e planejamento próprios "
            '(ex.: "Casa", para dividir com o cônjuge).'
        )
        with st.form("workspace-new", clear_on_submit=True):
            name = st.text_input("Nome", max_chars=60)
            if st.form_submit_button("Criar workspace"):
                created = call(client().post, "/workspaces", {"name": name})
                switch_workspace(created["id"], f"Workspace {created['name']} criado.")


def whole(number: int) -> str:
    """Contagem com separador de milhar: 12345 -> 12.345."""
    return f"{number:,}".replace(",", ".")


def admin_page() -> None:
    """Totais do sistema para quem o administra (ADMIN_EMAILS na API): só contagens."""
    st.header("Administração do sistema")
    st.caption(
        "Totais do sistema inteiro, sem contar a demo pública. Só contagens: o painel não "
        "mostra nomes, e-mails nem valores de ninguém."
    )
    stats = call(client().get, "/admin/stats")
    metric_grid(
        "admin",
        [
            ("Contas", whole(stats["users"]), None),
            ("Contas novas", whole(stats["new_users_30d"]), "Criadas nos últimos 30 dias"),
            ("Workspaces", whole(stats["workspaces"]), None),
            (
                "Compartilhados",
                whole(stats["shared_workspaces"]),
                "Workspaces com duas ou mais pessoas",
            ),
            ("Lançamentos", whole(stats["planned_entries"]), "Lançamentos do planejamento"),
            ("Transações", whole(stats["transactions"]), None),
            ("Planilhas importadas", whole(stats["planning_imports"]), None),
            ("Extratos importados", whole(stats["statement_imports"]), None),
        ],
        per_row=4,
    )


# título -> (página, caminho na URL, ícone)
PAGES = {
    "Hoje": (today_page, "hoje", ":material/today:"),
    "Painel": (dashboard, "painel", ":material/dashboard:"),
    "Meu mês": (planning_page, "meu-mes", ":material/event_note:"),
    "Extrato": (transactions_page, "extrato", ":material/receipt_long:"),
    "Configurações": (settings_page, "configuracoes", ":material/settings:"),
}
# fora do menu, mas os endereços continuam abrindo (links salvos): cada um cai na seção
# certa de uma das páginas acima
HIDDEN_PAGES = {
    "Planejamento": (planning_page, "planejamento", ":material/event_note:"),
    "Transações": (transactions_page, "transacoes", ":material/receipt_long:"),
    "Importar extrato": (import_page, "importar", ":material/upload_file:"),
    "Regras": (rules_page, "regras", ":material/rule:"),
    "Exportar": (export_page, "exportar", ":material/download:"),
    "Membros": (members_page, "membros", ":material/group:"),
    "Minha conta": (my_account_page, "minha-conta", ":material/person:"),
    "Contas e categorias": (registry_page, "cadastros", ":material/category:"),
}
# só no menu de quem administra o sistema (a API confere de novo a cada pedido)
ADMIN_PAGES = {"Admin": (admin_page, "admin", ":material/admin_panel_settings:")}


def menu_pages(user: dict[str, Any]) -> dict[str, tuple[Any, str, str]]:
    return {**PAGES, **ADMIN_PAGES} if user.get("is_admin") else PAGES


def delete_account_section(user: dict[str, Any]) -> None:
    with st.expander("Excluir conta"):
        if user.get("email") == DEMO_EMAIL:
            st.caption("A conta demo é pública e não pode ser excluída.")
            return
        st.warning(
            "Apaga a sua conta e os workspaces de que você é dono, com todos os dados deles "
            "(contas, transações, planejamento, salário...). Nos workspaces de outras pessoas, "
            "você sai. Não dá para desfazer."
        )
        confirm = st.text_input("Digite EXCLUIR para confirmar", key="delete_confirm")
        if st.button(
            "Excluir minha conta",
            type="primary",
            width="stretch",
            disabled=confirm.strip().upper() != "EXCLUIR",
        ):
            call(client().delete, "/users/me")
            via_google = st.session_state.get("via_google")
            end_session()
            st.session_state["farewell"] = "Sua conta e todos os dados foram excluídos."
            if via_google:
                st.logout()  # senão o cookie do Google entraria de novo e criaria outra conta
            st.rerun()


def main() -> None:
    st.logo(logo_svg(theme_color("primaryColor"), theme_color("textColor")), size="large")
    if token := st.query_params.get("convite"):
        st.session_state["invite_token"] = token  # guardado até entrar e aceitar
    google_session()
    # grava, apaga ou (na tela de login) lê o cookie que mantém o login ao recarregar
    if saved := session_cookie.sync(st.session_state.get("token")):
        restore_session(saved)
        st.rerun()  # entra direto, ou apaga o cookie se o token não valia mais
    if not st.session_state.get("token"):
        # Os endereços das páginas também existem deslogado (mostrando o login):
        # um link para /planejamento abre o login e, depois de entrar, a página
        # pedida, em vez do aviso "Page not found".
        login = st.Page(login_page, title="Entrar", url_path="entrar", default=True)
        protected = [
            st.Page(login_page, title=title, url_path=path)
            for title, (_fn, path, _icon) in {**PAGES, **HIDDEN_PAGES, **ADMIN_PAGES}.items()
        ]
        st.navigation([login, *protected], position="hidden").run()
        return
    # Menu no topo: no celular vira um botão que fecha sozinho depois da escolha
    # (o menu lateral ficava aberto cobrindo a página).
    pages = [
        st.Page(fn, title=title, url_path=path, icon=icon, default=index == 0)
        for index, (title, (fn, path, icon)) in enumerate(
            menu_pages(st.session_state.get("user", {})).items()
        )
    ] + [
        st.Page(fn, title=title, url_path=path, icon=icon, visibility="hidden")
        for title, (fn, path, icon) in HIDDEN_PAGES.items()
    ]
    # para st.switch_page (os cliques do Painel): páginas de função não têm arquivo
    st.session_state["nav_pages"] = {pg.url_path: pg for pg in pages}
    page = st.navigation(pages, position="top")
    # ao trocar de página, recarrega os workspaces: o papel pode ter mudado (outra pessoa
    # pode ter promovido, rebaixado ou removido você)
    if st.session_state.get("last_page") != page.url_path:
        st.session_state["last_page"] = page.url_path
        st.session_state.pop("workspaces", None)
    user = st.session_state.get("user", {})
    with st.sidebar:  # só o que muda o conteúdo de todas as páginas: o workspace
        st.caption(f"Olá, {user.get('full_name', '')}")
        workspace_picker()
        period_picker()
        asked_help = st.button(
            "Como usar", icon=":material/help:", key="help-open", width="stretch"
        )
    show_help = asked_help or needs_help()
    if show_help:
        help_dialog()
    # o aviso tem lugar fixo, vazio quando não há: ele some na rodada seguinte e, sem isso,
    # tudo abaixo mudaria de posição e o navegador recriaria fechadas as seções abertas
    # (como a confirmação de desfazer logo depois de importar)
    notice_slot = st.empty()
    if notice := st.session_state.pop("notice", None):
        notice_slot.success(notice)
    invite_banner()
    if not show_help:  # o aviso flutuante cobriria o título da janela no celular
        demo_tip()
    if not can_edit():
        st.caption(f":material/visibility: {READ_ONLY}")  # uma linha, sem caixa
    page.run()


main()
