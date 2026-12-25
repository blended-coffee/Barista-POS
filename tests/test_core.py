from decimal import Decimal as D

import pytest

from barista_pos.core.cart import Cart, CartError
from barista_pos.core.totals import NOT_APPLICABLE, Line, Rules, Tax, calculate, tax_problems
from barista_pos.hardware.scanner import KeyBurst


def vat(rate="12", **kw):
    return Tax("On Net Total", "VAT", D(rate), description="VAT", **kw)


def test_exclusive_tax():
    t = calculate([Line(D(2), D("125")), Line(D(1), D("380"))], Rules([vat()], round_total=False))
    assert (t.net_total, t.taxes[0].amount, t.payable) == (D("630.00"), D("75.60"), D("705.60"))


@pytest.mark.parametrize("unrounded", [True, False])
def test_inclusive_tax_keeps_shelf_price(unrounded):
    lines = [Line(D(3), D("33.33")), Line(D(1), D("0.99")), Line(D(7), D("19.95"))]
    t = calculate(lines, Rules([vat(inclusive=True)], round_total=False, unrounded_inclusive_net=unrounded))
    assert t.grand_total == t.total == D("240.63")


def test_previous_row_and_actual():
    taxes = [
        Tax("Actual", "Service", amount=D("10")),
        Tax("On Previous Row Total", "VAT", D("10"), row_id=1),
        Tax("On Previous Row Amount", "Levy", D("50"), row_id=2),
        Tax("On Item Quantity", "Bag", D("0.5")),
    ]
    t = calculate([Line(D(1), D(30)), Line(D(2), D(30))], Rules(taxes, round_total=False))
    assert [r.amount for r in t.taxes] == [D("10.00"), D("10.00"), D("5.00"), D("1.50")]
    assert t.grand_total == D("116.50")


def test_item_tax_override():
    lines = [Line(D(1), D(100)), Line(D(1), D(100), {"VAT": "0"}), Line(D(1), D(100), {"VAT": NOT_APPLICABLE})]
    assert calculate(lines, Rules([vat()])).taxes[0].amount == D("12.00")


def test_rounded_total():
    line = [Line(D(1), D("10.13"))]
    assert calculate(line, Rules()).payable == D("10.00")
    assert calculate(line, Rules(smallest_fraction=D("0.05"))).payable == D("10.15")
    assert calculate([Line(D(1), D("0.30"))], Rules()).payable == D("0.30")


def test_empty_cart_is_zero():
    assert calculate([], Rules([Tax("Actual", "Fee", amount=D(5))])).payable == 0


def test_unsupported_taxes_are_reported():
    assert tax_problems([Tax("Mystery", "X"), Tax("On Previous Row Total", "Y", row_id=2)])
    assert not tax_problems([vat()])


def item(**kw):
    return {"item_code": "A", "name": "A", "uom": "Nos", "rate": D(5), "tax_rates": {}, "tracked": False} | kw


def test_cart():
    cart = Cart()
    cart.add(item())
    assert cart.add(item()) == 0 and cart.lines[0].qty == 2
    cart.add(item(uom="Box", rate=D(50)))
    assert len(cart.lines) == 2
    cart.set_qty(0, "1.5")
    assert cart.totals().total == D("57.50")
    cart.change_qty(1, -1)
    assert len(cart.lines) == 1
    for bad in ("x", "-1", "NaN", "Infinity"):
        with pytest.raises(CartError):
            cart.set_qty(0, bad)
    for blocked in (item(tracked=True), item(rate=None)):
        with pytest.raises(CartError):
            cart.add(blocked)


def feed(burst, text, gap, start=100.0):
    now = start
    for c in text:
        now += gap
        burst.feed(c, now)
    return burst.enter(now + gap)


def test_scan_vs_typing():
    assert feed(KeyBurst(), "4800012345678", 0.01) == "4800012345678"
    assert feed(KeyBurst(), "4800012345678", 0.15) is None
    assert feed(KeyBurst(), "12", 0.01) is None
    burst = KeyBurst()
    burst.feed("m", 10.0)
    assert feed(burst, "12345", 0.01, start=11.0) == "12345"
