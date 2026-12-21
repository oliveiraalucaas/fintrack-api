from decimal import Decimal


def brl(value: str | float | Decimal) -> str:
    """'1234.5' -> 'R$ 1.234,50'."""
    number = Decimal(str(value))
    text = f"{abs(number):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-R$ {text}" if number < 0 else f"R$ {text}"


def percent(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}%".replace(".", ",")
