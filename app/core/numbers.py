from decimal import ROUND_HALF_UP, Decimal


def percentage(part: Decimal | int, whole: Decimal | int) -> float:
    """Percentual com 1 casa, arredondando meio para cima (110,05% -> 110,1%).

    Feito em Decimal porque o round() de float arredonda 110.05 para 110.0.
    """
    if not whole:
        return 0.0
    value = Decimal(part) / Decimal(whole) * 100
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
