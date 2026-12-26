"""Gráficos do FinTrack em ECharts (st.echarts_chart).

O ECharts do Streamlit não formata real brasileiro, então cada valor vai também como
texto pronto ("R$ 1.234,56") numa coluna do próprio dataset, que as dicas e os rótulos
leem com {@coluna}. As cores vêm do tema ativo, passadas pelo app.py: o gráfico acompanha
o modo claro e o escuro sem repetir as cores do config.toml aqui.
"""

from pathlib import Path
from typing import Any

import pandas as pd

# Carimbo do arquivo carregado: o app.py compara com o arquivo em disco e recarrega este
# módulo quando um deploy o troca sem reiniciar o processo.
LOADED_MTIME = Path(__file__).stat().st_mtime_ns

Option = dict[str, Any]

# barras deitadas: espaço para o nome da categoria de cada linha (as metas têm rótulo de
# duas linhas e precisam de mais)
ROW_HEIGHT = 36
BUDGET_ROW_HEIGHT = 48
# nível de cada status de meta, na ordem das cores (ok, perto do limite, estourou)
BUDGET_LEVEL = {"ok": 0, "warning": 1, "exceeded": 2}
# trilho atrás das barras de meta: cinza translúcido, serve no modo claro e no escuro
TRACK = "rgba(148, 163, 184, 0.18)"
# teto da faixa "saldo positivo" do gráfico de saldo (a faixa precisa de um fim; nenhum
# saldo chega perto disto)
SALDO_TETO = 1e15


def bars_height(rows: int, row: int = ROW_HEIGHT) -> int:
    """Altura de um gráfico de barras deitadas com `rows` categorias."""
    return 24 + row * max(rows, 1)


def _category_axis() -> Option:
    # inverse: a primeira linha do dataset fica no topo
    return {
        "type": "category",
        "inverse": True,
        "axisTick": {"show": False},
        "axisLine": {"show": False},
    }


def category_bars(frame: pd.DataFrame) -> Option:
    """Despesas por categoria, da maior para a menor, com o valor na ponta da barra.

    `frame`: categoria, total (número), valor (texto em reais), parte (% do total, texto).
    A cor é a primeira da paleta do tema: gasto por categoria não é alerta, não vai em
    vermelho.
    """
    data = frame.sort_values("total", ascending=False)[["categoria", "total", "valor", "parte"]]
    return {
        "dataset": {"source": data.reset_index(drop=True)},
        "grid": {"left": 0, "right": 96, "top": 4, "bottom": 4, "containLabel": True},
        "xAxis": {"type": "value", "show": False},
        "yAxis": _category_axis(),
        "tooltip": {"trigger": "item", "formatter": "{b}<br/>{@valor} · {@parte} das despesas"},
        "series": [
            {
                "type": "bar",
                "encode": {"x": "total", "y": "categoria"},
                "barMaxWidth": 20,
                "selectedMode": "single",  # clicar numa barra abre as transações dela
                "label": {"show": True, "position": "right", "formatter": "{@valor}"},
            }
        ],
    }


def monthly_bars(frame: pd.DataFrame, income: str, expense: str) -> Option:
    """Receitas x despesas, um par de barras por mês.

    `frame`: mes (rótulo curto, "jan/26"), receitas e despesas (números) e os mesmos
    valores em texto (receitas_txt, despesas_txt), para a dica.
    """
    return {
        "dataset": {"source": frame.reset_index(drop=True)},
        "legend": {"top": 0, "left": 0},
        "grid": {"left": 0, "right": 0, "top": 40, "bottom": 0, "containLabel": True},
        "tooltip": {
            "trigger": "axis",
            "formatter": "{b0}<br/>Receitas: {@receitas_txt}<br/>Despesas: {@despesas_txt}",
        },
        "xAxis": {"type": "category", "axisTick": {"show": False}},
        "yAxis": {"type": "value", "axisLabel": {"formatter": "compact"}},
        "series": [
            {
                "type": "bar",
                "name": "Receitas",
                "encode": {"x": "mes", "y": "receitas"},
                "itemStyle": {"color": income},
                "barMaxWidth": 18,
            },
            {
                "type": "bar",
                "name": "Despesas",
                "encode": {"x": "mes", "y": "despesas"},
                "itemStyle": {"color": expense},
                "barMaxWidth": 18,
            },
        ],
    }


def budget_bars(frame: pd.DataFrame, ok: str, warning: str, exceeded: str) -> Option:
    """Metas do mês, como barras de progresso: o trilho é o limite, a barra é o gasto, na
    cor do status e com o status escrito ao lado (a cor nunca é a única pista).

    `frame`: categoria, uso (% do limite, número), nivel (BUDGET_LEVEL), rotulo (texto da
    ponta da barra, duas linhas) e detalhe (texto da dica).
    """
    top = max(100.0, float(frame["uso"].max()))
    colors = {BUDGET_LEVEL["ok"]: ok, BUDGET_LEVEL["warning"]: warning}
    # cor, texto e dica em cada barra: um visualMap por nível quebra o gráfico no ECharts do
    # Streamlit 1.69 ("reading 'stopAnimation'"); são poucas metas, então os dados vão na série
    rows = frame.reset_index(drop=True)
    bar = {"type": "bar", "barMaxWidth": 16, "barGap": "-100%"}
    return {
        "grid": {"left": 0, "right": 132, "top": 4, "bottom": 4, "containLabel": True},
        "xAxis": {"type": "value", "show": False, "min": 0, "max": top},
        "yAxis": {**_category_axis(), "data": list(rows["categoria"])},
        "tooltip": {"trigger": "item"},
        "series": [
            {
                **bar,
                "z": 3,
                "selectedMode": "single",  # clicar numa meta abre as transações dela
                "data": [
                    {
                        "name": row.categoria,
                        "value": float(row.uso),
                        "itemStyle": {"color": colors.get(int(row.nivel), exceeded)},
                        "tooltip": {"formatter": f"{row.categoria}<br/>{row.detalhe}"},
                    }
                    for row in rows.itertuples()
                ],
            },
            # o trilho (o limite) é uma série própria para o texto ficar depois do fim dele,
            # sempre no mesmo lugar, em vez de em cima do trilho quando a barra é curta
            {
                **bar,
                "z": 2,
                "silent": True,
                "tooltip": {"show": False},
                "itemStyle": {"color": TRACK},
                "label": {"show": True, "position": "right", "lineHeight": 16},
                "data": [
                    {"name": row.categoria, "value": top, "label": {"formatter": str(row.rotulo)}}
                    for row in rows.itertuples()
                ],
            },
        ],
    }


def balance_line(frame: pd.DataFrame, positive: str, negative: str) -> Option:
    """Saldo mês a mês: a linha muda de cor abaixo de zero (o eixo dos meses fica no zero).

    `frame`: mes (rótulo curto), saldo (número), saldo_txt (texto, para a dica).
    """
    return {
        "dataset": {"source": frame.reset_index(drop=True)},
        "grid": {"left": 0, "right": 12, "top": 16, "bottom": 0, "containLabel": True},
        "tooltip": {"trigger": "axis", "formatter": "{b0}<br/>Saldo: {@saldo_txt}"},
        "xAxis": {"type": "category", "boundaryGap": False, "axisTick": {"show": False}},
        "yAxis": {"type": "value", "axisLabel": {"formatter": "compact"}},
        "visualMap": {
            "type": "piecewise",
            "show": False,
            "dimension": "saldo",
            # numa linha o ECharts pinta em degradê e precisa de ao menos uma faixa com as
            # duas pontas: só "< 0" e ">= 0" (abertas) quebram o gráfico ("reading 'coord'")
            "pieces": [
                {"lt": 0, "color": negative},
                {"gte": 0, "lte": SALDO_TETO, "color": positive},
            ],
        },
        "series": [
            {
                "type": "line",
                "encode": {"x": "mes", "y": "saldo"},
                "symbolSize": 8,
                "lineStyle": {"width": 3},
                "areaStyle": {"opacity": 0.12},
            }
        ],
    }


def selected_index(event: Any) -> int | None:
    """Índice da barra clicada num gráfico com selectedMode (ou None, sem clique)."""
    groups = (event or {}).get("selection", {}).get("selected", [])
    for group in groups:
        if group.get("data_indices"):
            return int(group["data_indices"][0])
    return None
