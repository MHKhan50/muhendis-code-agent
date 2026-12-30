# Discount makes the basket total negative

A 10% discount on a £20 basket gives -£180 instead of £18.

```python
from shop.pricing import basket_total
basket_total([(10.0, 2)], percent=10)
```

expected: 18.0
actual: -180.0

Traceback from the till:

```
Traceback (most recent call last):
  File "shop/till.py", line 12, in checkout
  File "shop/pricing.py", line 15, in basket_total
    return round(total - discount(total, percent), 2)
  File "shop/pricing.py", line 10, in discount
    return round(total * percent, 2)
ValueError: basket total cannot be negative
```
