from shop.pricing import basket_total, line_total


def test_line_total():
    assert line_total(1.25, 4) == 5.0


def test_no_discount():
    assert basket_total([(2.0, 3), (1.5, 2)]) == 9.0


def test_ten_percent_off():
    assert basket_total([(10.0, 2)], percent=10) == 18.0
