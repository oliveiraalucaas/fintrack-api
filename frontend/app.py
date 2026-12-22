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

from api_client import ApiError, FinTrackClient, api_url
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


# No celular (< 640 px) o Streamlit empilha as colunas, uma por linha: os cards de
# indicadores ocupavam duas telas. Nos grupos de cards (containers com key "metrics-*")
# as colunas ficam em pares e o valor usa uma fonte menor.
MOBILE_CSS = """
<style>
@media (max-width: 640px) {
  /* Todos os cards numa grade só de 2 por linha (cada linha de st.columns
     quebraria sozinha em 2+1). */
  [class*="st-key-metrics-"] {
    flex-direction: row !important;
    flex-wrap: wrap !important;
    gap: 0.75rem 1rem !important;
  }
  [class*="st-key-metrics-"] > [data-testid="stLayoutWrapper"],
  [class*="st-key-metrics-"] [data-testid="stHorizontalBlock"] {
    display: contents !important;
  }
  [class*="st-key-metrics-"] [data-testid="stColumn"] {
    flex: 0 0 calc(50% - 0.5rem) !important;
    min-width: calc(50% - 0.5rem) !important;
    width: calc(50% - 0.5rem) !important;
  }
  [class*="st-key-metrics-"] [data-testid="stMetricValue"] {
    font-size: 1.45rem !important;
  }
}
</style>
"""

# Coluna principal mais larga e o resto compacto: no celular, descrição, valor e status
# aparecem sem precisar arrastar a tabela.
MEDIUM = st.column_config.TextColumn(width="medium")
SMALL = st.column_config.TextColumn(width="small")


def metric_grid(key: str, items: list[tuple[str, str, str | None]], per_row: int) -> None:
    """Cards de indicadores: `per_row` por linha no computador, dois por linha no celular."""
    with st.container(key=f"metrics-{key}"):
        for start in range(0, len(items), per_row):
            columns = st.columns(per_row)
            for column, (label, value, help_text) in zip(
                columns, items[start : start + per_row], strict=False
            ):
                column.metric(label, value, help=help_text)


def table(frame: pd.DataFrame, wide: str = "Descrição") -> None:
    """Tabela com a coluna `wide` média e as outras pequenas."""
    st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        column_config={c: (MEDIUM if c == wide else SMALL) for c in frame.columns},
    )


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


def legal_links() -> str:
    """Links da política de privacidade e dos termos (páginas servidas pela API)."""
    return f"[Privacidade]({api_url()}/privacidade) · [Termos de uso]({api_url()}/termos)"


def login_page() -> None:
    st.title("FinTrack")
    st.caption("Importe extratos, categorize gastos automaticamente e acompanhe suas metas.")
    if farewell := st.session_state.pop("farewell", None):
        st.success(farewell)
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
    st.caption(legal_links())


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

    metric_grid(
        "dash",
        [
            ("Receitas", brl(summary["income"]), None),
            ("Despesas", brl(summary["expenses"]), None),
            ("Saldo", brl(summary["net"]), None),
            ("Taxa de poupança", percent(summary["savings_rate"]), None),
        ],
        per_row=4,
    )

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
            table(
                pd.DataFrame(
                    {
                        "Descrição": top["description"],
                        "Valor": top["amount"].map(brl),
                        "Data": pd.to_datetime(top["date"]).dt.strftime("%d/%m"),
                    }
                )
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
    table(
        pd.DataFrame(
            {
                "Descrição": frame["description"],
                "Valor": frame["amount"].map(brl),
                "Data": pd.to_datetime(frame["date"]).dt.strftime("%d/%m/%Y"),
                "Categoria": frame["category_id"].map(names).fillna("Sem categoria"),
                "Origem": frame["categorized_by"].map({"rule": "regra", "manual": "manual"}),
                "Conta": frame["account_id"].map(account_names),
            }
        )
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


# ------------------------------------------------------------------ planejamento

MONTH_NAMES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
STATUS_TEXT = {"pending": "Pendente", "paid": "Pago"}


def month_label(month: str) -> str:
    year, number = month.split("-")
    return f"{MONTH_NAMES[int(number) - 1]}/{year}"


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
                "Status": STATUS_TEXT[e["status"]],
                "Vencimento": due,
                "Parcela": e.get("installment_label") or "",
                "Pessoa": e.get("person") or "",
                "Previsto": brl(e["expected_amount"]),
            }
        rows.append(row)
    return pd.DataFrame(rows)


def planning_page() -> None:
    st.header("Planejamento")
    st.caption(
        "Contas do mês, parcelas e valores a receber de outras pessoas, "
        "com valor previsto e valor real."
    )
    api = client()
    current = dt.date.today().strftime("%Y-%m")
    months = call(api.get, "/planning/summary", month=current)["available_months"]
    options = sorted(set(months) | {current})
    month = st.selectbox(
        "Mês", options, index=options.index(current), format_func=month_label, key="plan-month"
    )
    data = call(api.get, "/planning/summary", month=month)

    metric_grid(
        "plan",
        [
            (
                "Entradas do mês",
                brl(data["total_income"]),
                f"Inclui o salário fixo de {brl(data['salary'])}",
            ),
            (
                "Renda total",
                brl(data["total_with_receivables"]),
                "Entradas + a receber de terceiros",
            ),
            ("Despesas do mês", brl(data["expenses_total"]), None),
            ("Saldo atual", brl(data["current_balance"]), "Entradas - despesas"),
            (
                "Previsão de sobra",
                brl(data["forecast_surplus"]),
                "Renda total menos todas as contas previstas",
            ),
            ("A receber de terceiros", brl(data["receivables_total"]), None),
        ],
        per_row=3,
    )
    st.caption(
        f"{percent(data['committed_percentage'])} da renda total comprometida · "
        f"{brl(data['expenses_pending'])} em contas ainda pendentes"
    )

    salary_section(month)

    st.subheader(f"Despesas do mês ({len(data['expenses'])})")
    if not data["expenses"]:
        st.info("Nenhuma despesa lançada neste mês.")
    else:
        table(entries_frame(data["expenses"]))
        with st.form("plan-status"):
            st.markdown("**Alterar status**")
            by_label = {entry_label(e): e for e in data["expenses"]}
            chosen = st.selectbox("Lançamento", list(by_label))
            new_status = st.radio(
                "Status", ["pending", "paid"], format_func=STATUS_TEXT.get, horizontal=True
            )
            actual = st.number_input(
                "Valor real pago (opcional)", min_value=0.0, value=None, step=0.01, format="%.2f"
            )
            if st.form_submit_button("Confirmar"):
                payload: dict[str, Any] = {"status": new_status}
                if actual:
                    payload["actual_amount"] = money(actual)
                call(client().patch, f"/planning/entries/{by_label[chosen]['id']}", payload)
                st.toast(f"Status atualizado para {STATUS_TEXT[new_status]}")
                st.rerun()

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader(f"A receber ({len(data['receivables'])})")
        if not data["receivables"]:
            st.info("Nenhum valor pendente.")
        else:
            table(entries_frame(data["receivables"], receivable=True), wide="Descrição")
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
        st.subheader("Total por pessoa")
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

    # sem salário fixo, os meses futuros só têm as parcelas lançadas e ficariam negativos à
    # toa; com ele, a previsão dos próximos meses faz sentido
    evolution = data["balance_evolution"]
    if not float(data["salary"]):
        evolution = [m for m in evolution if m["month"] <= month]
    if evolution:
        st.subheader("Evolução do saldo")
        frame = pd.DataFrame(evolution)
        frame["balance"] = frame["balance"].astype(float)
        frame["mês"] = frame["month"].map(month_label)
        chart = (
            alt.Chart(frame)
            .mark_bar(cornerRadiusEnd=3)
            .encode(
                x=alt.X("mês:N", sort=list(frame["mês"]), title=None),
                y=alt.Y("balance:Q", title="R$", axis=BRL_AXIS),
                color=alt.condition(alt.datum.balance >= 0, alt.value(GREEN), alt.value(RED)),
                tooltip=["mês:N", alt.Tooltip("balance:Q", title="Saldo", format=",.2f")],
            )
        )
        st.altair_chart(chart, width="stretch")

    st.subheader("Adicionar registro")
    entry_tab, receivable_tab = st.tabs(["Lançamento", "A receber"])
    with entry_tab:
        entry_form()
    with receivable_tab:
        receivable_form()


def salary_section(month: str) -> None:
    status = call(client().get, "/planning/salary", month=month)
    current = status["current"]
    title = f"Salário fixo: {brl(current['amount'])}" if current else "Salário fixo: não definido"
    with st.expander(title, expanded=current is None):
        if current:
            st.caption(
                f"Pago todo dia {current['pay_day']}, valendo desde "
                f"{month_label(current['effective_from'])}."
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


def entry_form() -> None:
    with st.form("plan-new-entry", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        kind = c1.selectbox(
            "Tipo",
            ["expense", "income"],
            format_func={"expense": "Despesa", "income": "Entrada"}.get,
        )
        status = c2.selectbox("Status", ["pending", "paid"], format_func=STATUS_TEXT.get)
        due = c3.date_input("Data", value=dt.date.today(), format="DD/MM/YYYY")
        description = st.text_input("Descrição", placeholder="Ex: Aluguel, Academia...")
        person = st.text_input("Pessoa (opcional)", placeholder="Ex: Eu, Ana...")
        c1, c2, c3, c4 = st.columns(4)
        current = c1.number_input("Parcela atual", min_value=1, max_value=120, value=1)
        total = c2.number_input("Total de parcelas", min_value=1, max_value=120, value=1)
        expected = c3.number_input("Valor previsto", min_value=0.0, value=None, format="%.2f")
        actual = c4.number_input("Valor real", min_value=0.0, value=None, format="%.2f")
        if st.form_submit_button("Salvar", type="primary"):
            created = call(
                client().post,
                "/planning/entries",
                {
                    "kind": kind,
                    "status": status,
                    "due_date": due.isoformat(),
                    "description": description,
                    "person": person or None,
                    "installment_current": int(current),
                    "installment_total": int(total),
                    "expected_amount": money(expected) if expected else None,
                    "actual_amount": money(actual) if actual else None,
                },
            )
            count = len(created["entries"])
            st.toast("Salvo!" if count == 1 else f"Salvo: {count} parcelas criadas")
            st.rerun()


def receivable_form() -> None:
    with st.form("plan-new-receivable", clear_on_submit=True):
        c1, c2 = st.columns(2)
        due = c1.date_input("Data", value=dt.date.today(), format="DD/MM/YYYY")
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


# título -> (página, caminho na URL, ícone)
PAGES = {
    "Painel": (dashboard, "painel", ":material/dashboard:"),
    "Planejamento": (planning_page, "planejamento", ":material/event_note:"),
    "Transações": (transactions_page, "transacoes", ":material/receipt_long:"),
    "Importar extrato": (import_page, "importar", ":material/upload_file:"),
    "Regras": (rules_page, "regras", ":material/rule:"),
    "Exportar": (export_page, "exportar", ":material/download:"),
}


def delete_account_section(user: dict[str, Any]) -> None:
    with st.expander("Excluir conta"):
        if user.get("email") == DEMO_EMAIL:
            st.caption("A conta demo é pública e não pode ser excluída.")
            return
        st.warning(
            "Apaga a sua conta e todos os dados dela (contas, transações, planejamento, "
            "salário...). Não dá para desfazer."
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
            st.session_state.clear()
            st.session_state["farewell"] = "Sua conta e todos os dados foram excluídos."
            if via_google:
                st.logout()  # senão o cookie do Google entraria de novo e criaria outra conta
            st.rerun()


def main() -> None:
    st.markdown(MOBILE_CSS, unsafe_allow_html=True)
    google_session()
    if not st.session_state.get("token"):
        # Os endereços das páginas também existem deslogado (mostrando o login):
        # um link para /planejamento abre o login e, depois de entrar, a página
        # pedida, em vez do aviso "Page not found".
        login = st.Page(login_page, title="Entrar", url_path="entrar", default=True)
        protected = [
            st.Page(login_page, title=title, url_path=path)
            for title, (_fn, path, _icon) in PAGES.items()
        ]
        st.navigation([login, *protected], position="hidden").run()
        return
    # Menu no topo: no celular vira um botão que fecha sozinho depois da escolha
    # (o menu lateral ficava aberto cobrindo a página).
    page = st.navigation(
        [
            st.Page(fn, title=title, url_path=path, icon=icon, default=index == 0)
            for index, (title, (fn, path, icon)) in enumerate(PAGES.items())
        ],
        position="top",
    )
    user = st.session_state.get("user", {})
    with st.sidebar:
        st.title("FinTrack")
        st.caption(f"Olá, {user.get('full_name', '')}")
        if st.button("Sair", width="stretch"):
            via_google = st.session_state.get("via_google")
            st.session_state.clear()
            if via_google:
                st.logout()  # apaga também o cookie do Google, senão entraria de novo
            st.rerun()
        st.caption(f"[Documentação da API]({api_url()}/docs) · {legal_links()}")
        delete_account_section(user)
    if notice := st.session_state.pop("notice", None):
        st.success(notice)
    page.run()


main()
