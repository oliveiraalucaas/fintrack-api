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


def month_options(today: dt.date, back: int = 23, ahead: int = 12) -> list[str]:
    """Meses 'AAAA-MM' do seletor global: dois anos para trás e um para a frente (parcelas
    e contas futuras do planejamento), do mais antigo para o mais novo."""
    base = today.year * 12 + today.month - 1
    return [f"{(base + i) // 12}-{(base + i) % 12 + 1:02d}" for i in range(-back, ahead + 1)]


def month_range(month: str, today: dt.date) -> tuple[dt.date, dt.date]:
    """Primeiro e último dia do mês; no mês corrente, até hoje (a comparação com o mês
    anterior usa os mesmos dias, então um mês pela metade não parece uma queda)."""
    year, number = (int(p) for p in month.split("-"))
    first = dt.date(year, number, 1)
    last = (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    if (year, number) == (today.year, today.month):
        last = today
    return first, last


def period_text(start: dt.date, end: dt.date) -> str:
    """'01/12 a 26/12/2026', ou com os dois anos quando eles mudam."""
    if start.year == end.year:
        return f"{start:%d/%m} a {end:%d/%m/%Y}"
    return f"{start:%d/%m/%Y} a {end:%d/%m/%Y}"


def status_changes(before: list[list[str] | None], after: list[list[str] | None]) -> dict[int, str]:
    """Linhas cujo status mudou na tabela. A coluna de selos aceita mais de um: vale o que
    foi escolhido agora (o que não estava antes); esvaziar a célula não muda nada."""
    changes = {}
    for row, (old, new) in enumerate(zip(before, after, strict=True)):
        old, new = list(old or []), list(new or [])
        added = [x for x in new if x not in old]
        if added:
            changes[row] = added[-1]
    return changes


WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def due_text(due: dt.date, today: dt.date) -> str:
    """'Atrasada desde 05/12', 'Vence hoje', 'Vence amanhã' ou 'Vence em 3 dias (29/12)'."""
    days = (due - today).days
    if days < 0:
        return f"Atrasada desde {due:%d/%m}"
    if days == 0:
        return "Vence hoje"
    if days == 1:
        return "Vence amanhã"
    return f"Vence em {days} dias ({due:%d/%m})"


def bills_due(
    entries: list[dict[str, object]], today: dt.date, days: int = 7
) -> list[dict[str, object]]:
    """Contas pendentes atrasadas ou que vencem nos próximos `days` dias, da mais urgente
    para a menos (as atrasadas primeiro)."""
    limit = today + dt.timedelta(days=days)
    due = [
        e
        for e in entries
        if e.get("status") == "pending" and dt.date.fromisoformat(str(e["due_date"])) <= limit
    ]
    return sorted(due, key=lambda e: str(e["due_date"]))


def format_phone(digits: str | None) -> str:
    """'5511999990000' vira '(11) 99999-0000'; números de fora ficam com '+'."""
    if not digits:
        return ""
    if digits.startswith("55") and len(digits) in (12, 13):
        local = digits[4:]
        return f"({digits[2:4]}) {local[:-4]}-{local[-4:]}"
    return f"+{digits}"
