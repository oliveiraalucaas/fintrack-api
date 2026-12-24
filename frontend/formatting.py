import datetime as dt
from decimal import Decimal
from pathlib import Path

# Carimbo do arquivo carregado: o app.py compara com o arquivo em disco e recarrega este
# módulo quando um deploy o troca sem reiniciar o processo.
LOADED_MTIME = Path(__file__).stat().st_mtime_ns


def brl(value: str | float | Decimal) -> str:
    """'1234.5' -> 'R$ 1.234,50'."""
    number = Decimal(str(value))
    text = f"{abs(number):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-R$ {text}" if number < 0 else f"R$ {text}"


def brl_whole(value: str | float | Decimal) -> str:
    """'908.08' -> 'R$ 908': reais sem centavos, para rótulos curtos de gráfico."""
    return brl(round(Decimal(str(value)))).removesuffix(",00")


def percent(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}%".replace(".", ",")


def month_before(day: dt.date) -> dt.date:
    """O mesmo dia no mês anterior (31/03 vira 28 ou 29/02)."""
    first = day.replace(day=1) - dt.timedelta(days=1)
    return first.replace(day=min(day.day, first.day))
