from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

# Valores monetários trafegam como string decimal ("-42.90") para não perder precisão.
Money = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int
