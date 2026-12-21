from decimal import Decimal

import pytest

from app.core.numbers import percentage


@pytest.mark.parametrize(
    ("part", "whole", "expected"),
    [
        (Decimal("550.25"), Decimal("500"), 110.1),
        (Decimal("1"), Decimal("3"), 33.3),
        (Decimal("2"), Decimal("3"), 66.7),
        (0, 100, 0.0),
        (5, 0, 0.0),
    ],
)
def test_percentage(part: Decimal, whole: Decimal, expected: float) -> None:
    assert percentage(part, whole) == expected
