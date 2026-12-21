"""Interface web da FinTrack API (Streamlit).

Rodar: streamlit run frontend/app.py
A URL da API vem de FINTRACK_API_URL (padrão: a API de produção).
"""

import datetime as dt
import sys
from pathlib import Path
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))

from api_client import ApiError, FinTrackClient
from formatting import brl, percent

DEMO_EMAIL = "demo@fintrack.dev"
DEMO_PASSWORD = "demo1234"  # noqa: S105 - conta pública de demonstração
GREEN, RED = "#0f766e", "#e11d48"
STATUS_LABEL = {
    "ok": ":green[dentro da meta]",
    "warning": ":orange[perto do limite]",
    "exceeded": ":red[estourou]",
}
# eixo em reais no formato brasileiro: 8000 -> 8.000
BRL_AXIS = alt.Axis(labelExpr="replace(format(datum.value, ',.0f'), ',', '.')")

st.set_page_config(page_title="FinTrack", page_icon="💰", layout="wide")


# ------------------------------------------------------------------ sessão


def client() -> FinTrackClient:
    return FinTrackClient(token=st.session_state.get("token"))


def call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Executa uma chamada à API mostrando o erro na tela (e deslogando se o token expirou)."""
    try:
        return fn(*args, **kwargs)
    except ApiError as exc:
        if exc.status_code == 401 and st.session_state.get("token"):
            st.session_state.clear()
            st.warning("Sua sessão expirou. Entre de novo.")
            st.rerun()
        st.error(exc.detail)
        st.stop()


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


def login_page() -> None:
    st.title("FinTrack")
    st.caption("Importe extratos, categorize gastos automaticamente e acompanhe suas metas.")
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Entrar")
        google_login_section()
        with st.form("login"):
            email = st.text_input("E-mail")
            password = st.text_input("Senha", type="password")
            if st.form_submit_button("Entrar", type="primary", width="stretch"):
                login(email, password)
        if st.button("Entrar com a conta demo", width="stretch"):
            login(DEMO_EMAIL, DEMO_PASSWORD)
        st.caption("A conta demo tem 6 meses de dados fictícios e é recriada a cada deploy.")
    with right:
        st.subheader("Criar conta")
        with st.form("register"):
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


# ------------------------------------------------------------------ dados de apoio


def accounts() -> list[dict[str, Any]]:
    return list(call(client().get, "/accounts"))


def categories() -> dict[int, str]:
    return {c["id"]: c["name"] for c in call(client().get, "/categories")}


def period_filters(key: str) -> tuple[dt.date, dt.date, int | None]:
    today = dt.date.today()
    account_list = accounts()
    left, right = st.columns([2, 1])
    with left:
        chosen = st.date_input(
            "Período",
            value=(today.replace(day=1), today),
            format="DD/MM/YYYY",
            key=f"{key}-period",
        )
    with right:
        options = {"Todas as contas": None} | {a["name"]: a["id"] for a in account_list}
        account = st.selectbox("Conta", list(options), key=f"{key}-account")
    start, end = chosen if isinstance(chosen, tuple) and len(chosen) == 2 else (today, today)
    return start, end, options[account]


# ------------------------------------------------------------------ páginas


def dashboard() -> None:
    st.header("Painel")
    start, end, account_id = period_filters("dash")
    api = client()
    params = {"start_date": start, "end_date": end, "account_id": account_id}
    summary = call(api.get, "/reports/summary", **params)

    cols = st.columns(4)
    cols[0].metric("Receitas", brl(summary["income"]))
    cols[1].metric("Despesas", brl(summary["expenses"]))
    cols[2].metric("Saldo", brl(summary["net"]))
    cols[3].metric("Taxa de poupança", percent(summary["savings_rate"]))

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Despesas por categoria")
        report = call(api.get, "/reports/by-category", **params)
        frame = pd.DataFrame(report["categories"])
        if frame.empty:
            st.info("Nenhuma despesa no período.")
        else:
            frame["total"] = frame["total"].astype(float)
            frame["valor"] = frame["total"].map(brl)
            chart = (
                alt.Chart(frame)
                .mark_bar(color=RED, cornerRadiusEnd=3)
                .encode(
                    x=alt.X("total:Q", title="R$", axis=BRL_AXIS),
                    y=alt.Y("category_name:N", sort="-x", title=None),
                    tooltip=[
                        alt.Tooltip("category_name:N", title="Categoria"),
                        alt.Tooltip("valor:N", title="Total"),
                        alt.Tooltip("percentage:Q", title="% do total"),
                    ],
                )
            )
            st.altair_chart(chart, width="stretch")
    with right:
        st.subheader("Últimos 12 meses")
        monthly = pd.DataFrame(call(api.get, "/reports/monthly", account_id=account_id)["months"])
        long = monthly.melt(
            id_vars="month", value_vars=["income", "expenses"], var_name="tipo", value_name="valor"
        )
        long["valor"] = long["valor"].astype(float)
        long["tipo"] = long["tipo"].map({"income": "Receitas", "expenses": "Despesas"})
        chart = (
            alt.Chart(long)
            .mark_bar()
            .encode(
                x=alt.X("month:N", title=None),
                xOffset="tipo:N",
                y=alt.Y("valor:Q", title="R$", axis=BRL_AXIS),
                color=alt.Color(
                    "tipo:N",
                    scale=alt.Scale(domain=["Receitas", "Despesas"], range=[GREEN, RED]),
                    legend=alt.Legend(orient="top", title=None),
                ),
                tooltip=["month:N", "tipo:N", alt.Tooltip("valor:Q", format=",.2f")],
            )
        )
        st.altair_chart(chart, width="stretch")

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Metas do mês")
        status = call(api.get, "/budgets/status")
        if not status["budgets"]:
            st.info("Nenhuma meta cadastrada. Crie metas pela API em POST /budgets.")
        for budget in status["budgets"]:
            st.progress(
                min(budget["percentage_used"] / 100, 1.0),
                text=(
                    f"**{budget['category_name']}**: {brl(budget['spent'])} de "
                    f"{brl(budget['monthly_limit'])} ({percent(budget['percentage_used'])}) "
                    f"{STATUS_LABEL[budget['status']]}"
                ),
            )
    with right:
        st.subheader("Maiores despesas")
        top = pd.DataFrame(call(api.get, "/reports/top-expenses", limit=8, **params)["items"])
        if top.empty:
            st.info("Nenhuma despesa no período.")
        else:
            st.dataframe(
                pd.DataFrame(
                    {
                        "Data": pd.to_datetime(top["date"]).dt.strftime("%d/%m"),
                        "Descrição": top["description"],
                        "Valor": top["amount"].map(brl),
                    }
                ),
                hide_index=True,
                width="stretch",
                column_config={
                    "Data": st.column_config.TextColumn(width="small"),
                    "Valor": st.column_config.TextColumn(width="small"),
                },
            )


def transactions_page() -> None:
    st.header("Transações")
    start, end, account_id = period_filters("tx")
    left, middle, right = st.columns([2, 1, 1])
    search = left.text_input("Buscar na descrição")
    kind_label = middle.selectbox("Tipo", ["Todas", "Despesas", "Receitas"])
    only_uncategorized = right.checkbox("Só sem categoria")
    page_size = 50
    page = st.columns([1, 5])[0].number_input("Página", min_value=1, value=1, step=1)

    result = call(
        client().get,
        "/transactions",
        start_date=start,
        end_date=end,
        account_id=account_id,
        search=search or None,
        kind={"Despesas": "expense", "Receitas": "income"}.get(kind_label),
        uncategorized=True if only_uncategorized else None,
        limit=page_size,
        offset=(int(page) - 1) * page_size,
    )
    st.caption(f"{result['total']} transações encontradas")
    if not result["items"]:
        return
    names = categories()
    account_names = {a["id"]: a["name"] for a in accounts()}
    frame = pd.DataFrame(result["items"])
    st.dataframe(
        pd.DataFrame(
            {
                "Data": pd.to_datetime(frame["date"]).dt.strftime("%d/%m/%Y"),
                "Descrição": frame["description"],
                "Categoria": frame["category_id"].map(names).fillna("Sem categoria"),
                "Origem": frame["categorized_by"].map({"rule": "regra", "manual": "manual"}),
                "Conta": frame["account_id"].map(account_names),
                "Valor": frame["amount"].map(brl),
            }
        ),
        hide_index=True,
        width="stretch",
    )


def import_page() -> None:
    st.header("Importar extrato")
    st.caption(
        "CSV da conta ou da fatura do Nubank, OFX ou CSV com colunas de data, descrição e valor. "
        "Reenviar o mesmo arquivo não duplica nada."
    )
    account_list = accounts()
    if not account_list:
        st.info("Crie uma conta primeiro (POST /accounts).")
        return
    by_name = {a["name"]: a["id"] for a in account_list}
    account = st.selectbox("Conta de destino", list(by_name))
    uploaded = st.file_uploader("Arquivo", type=["csv", "ofx", "txt"])
    if uploaded is not None and st.button("Importar", type="primary"):
        result = call(
            client().upload_statement, by_name[account], uploaded.name, uploaded.getvalue()
        )
        cols = st.columns(3)
        cols[0].metric("Importadas", result["imported_count"])
        cols[1].metric("Já existiam", result["duplicate_count"])
        cols[2].metric("Com erro", result["error_count"])
        if result["errors"]:
            st.dataframe(pd.DataFrame(result["errors"]), hide_index=True)

    st.subheader("Histórico")
    history = call(client().get, "/imports")
    if not history:
        st.caption("Nenhuma importação ainda.")
        return
    frame = pd.DataFrame(history)
    st.dataframe(
        frame[["id", "filename", "format", "imported_count", "duplicate_count", "error_count"]],
        hide_index=True,
        width="stretch",
    )
    to_undo = st.selectbox(
        "Desfazer importação", frame["id"].tolist(), format_func=lambda i: f"#{i}"
    )
    if st.button("Desfazer (apaga as transações criadas por ela)"):
        deleted = call(client().delete, f"/imports/{to_undo}")
        st.success(f"{deleted['deleted_transactions']} transações apagadas.")


def rules_page() -> None:
    st.header("Regras de categorização")
    st.subheader("Sugestões")
    suggestions = call(client().get, "/rules/suggestions")
    if not suggestions:
        st.caption(
            "Sem sugestões por enquanto. Elas aparecem quando você categoriza à mão o mesmo "
            "estabelecimento 2 ou mais vezes."
        )
    for index, suggestion in enumerate(suggestions):
        with st.container(border=True):
            st.markdown(
                f"**{suggestion['pattern']}** → {suggestion['category_name']} "
                f"({suggestion['occurrences']} transações)"
            )
            st.caption("Exemplos: " + ", ".join(suggestion["examples"]))
            if st.button("Criar regra e recategorizar", key=f"accept-{index}"):
                payload = {k: suggestion[k] for k in ("pattern", "match_type", "category_id")}
                call(client().post, "/rules", payload)
                updated = call(client().post, "/transactions/recategorize")
                st.success(f"Regra criada; {updated['updated']} transações atualizadas.")

    st.subheader("Testar uma descrição")
    with st.form("rule-test"):
        description = st.text_input("Descrição", value="UBER *TRIP")
        amount = st.number_input("Valor", value=-25.0, step=1.0)
        if st.form_submit_button("Testar"):
            result = call(
                client().post, "/rules/test", {"description": description, "amount": amount}
            )
            if result["matched"]:
                st.success(f"Categoria: {categories().get(result['category_id'], '?')}")
            else:
                st.info("Nenhuma regra se aplica.")

    st.subheader(f"Regras atuais ({len(rules := call(client().get, '/rules'))})")
    names = categories()
    st.dataframe(
        pd.DataFrame(
            {
                "Padrão": [r["pattern"] for r in rules],
                "Tipo": [r["match_type"] for r in rules],
                "Categoria": [names.get(r["category_id"]) for r in rules],
                "Prioridade": [r["priority"] for r in rules],
            }
        ),
        hide_index=True,
        width="stretch",
    )


def export_page() -> None:
    st.header("Exportar relatório")
    start, end, account_id = period_filters("export")
    params = {"start_date": start, "end_date": end, "account_id": account_id}
    name = f"fintrack-relatorio-{start}_{end}"
    if st.button("Gerar arquivos", type="primary"):
        st.session_state["export"] = {
            "xlsx": call(client().download, "/reports/export", format="xlsx", **params),
            "pdf": call(client().download, "/reports/export", format="pdf", **params),
            "name": name,
        }
    files = st.session_state.get("export")
    if files:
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


PAGES = {
    "Painel": dashboard,
    "Transações": transactions_page,
    "Importar extrato": import_page,
    "Regras": rules_page,
    "Exportar": export_page,
}


def main() -> None:
    google_session()
    if not st.session_state.get("token"):
        login_page()
        return
    user = st.session_state.get("user", {})
    with st.sidebar:
        st.title("FinTrack")
        st.caption(f"Olá, {user.get('full_name', '')}")
        page = st.radio("Navegação", list(PAGES), label_visibility="collapsed")
        st.divider()
        if st.button("Sair", width="stretch"):
            via_google = st.session_state.get("via_google")
            st.session_state.clear()
            if via_google:
                st.logout()  # apaga também o cookie do Google, senão entraria de novo
            st.rerun()
        st.caption("[Documentação da API](https://fintrack-api-psi.vercel.app/docs)")
    if notice := st.session_state.pop("notice", None):
        st.success(notice)
    PAGES[page]()


main()
