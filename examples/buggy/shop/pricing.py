"""Basket pricing for a small shop (example project with a planted bug)."""


def line_total(price: float, qty: int) -> float:
    return round(price * qty, 2)


def discount(total: float, percent: float) -> float:
    """Discount in pounds for a percentage off."""
    return round(total * percent, 2)


def basket_total(lines: list[tuple[float, int]], percent: float = 0.0) -> float:
    total = sum(line_total(p, q) for p, q in lines)
    return round(total - discount(total, percent), 2)
