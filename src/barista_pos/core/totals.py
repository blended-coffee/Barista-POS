"""Offline invoice totals, following ERPNext's controllers/taxes_and_totals.py.

Covers what a POS sale needs: every charge type, inclusive prices, item tax templates and
rounded totals. Document-level discounts are not supported.
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

ZERO = Decimal(0)
HUNDRED = Decimal(100)
NOT_APPLICABLE = "N/A"

CHARGE_TYPES = {
    "Actual",
    "On Net Total",
    "On Previous Row Amount",
    "On Previous Row Total",
    "On Item Quantity",
}


def dec(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value or 0))


def rnd(value: Decimal, places: int = 2) -> Decimal:
    # ERPNext's default ("Banker's Rounding (legacy)") rounds halves up, except at whole numbers.
    mode = ROUND_HALF_UP if places else ROUND_HALF_EVEN
    return value.quantize(Decimal(1).scaleb(-places), rounding=mode)


@dataclass
class Tax:
    charge_type: str
    account_head: str
    rate: Decimal = ZERO
    amount: Decimal = ZERO  # only for "Actual"
    description: str = ""
    row_id: int = 0  # 1-based row this one refers to
    inclusive: bool = False


@dataclass
class Line:
    qty: Decimal
    rate: Decimal
    # account_head -> rate or NOT_APPLICABLE, from the item's tax template
    tax_rates: dict = field(default_factory=dict)


@dataclass
class TaxRow:
    description: str
    account_head: str
    amount: Decimal
    inclusive: bool


@dataclass
class Totals:
    total: Decimal
    net_total: Decimal
    taxes: list[TaxRow]
    grand_total: Decimal
    rounded_total: Decimal
    payable: Decimal


@dataclass
class Rules:
    taxes: list[Tax] = field(default_factory=list)
    places: int = 2
    round_total: bool = True
    smallest_fraction: Decimal = ZERO
    # v16 taxes the unrounded net of an inclusive price; v15 the rounded one.
    unrounded_inclusive_net: bool = True


def tax_problems(taxes: list[Tax]) -> list[str]:
    """Tax setups we can't reproduce, so setup can refuse them rather than charge wrongly."""
    problems = []
    for i, tax in enumerate(taxes, 1):
        label = tax.description or tax.account_head
        if tax.charge_type not in CHARGE_TYPES:
            problems.append(f"Tax row {i} ({label}): unsupported type “{tax.charge_type}”.")
        if tax.charge_type.startswith("On Previous") and not 1 <= tax.row_id < i:
            problems.append(f"Tax row {i} ({label}): must refer to an earlier row.")
        if tax.charge_type == "Actual" and tax.inclusive:
            problems.append(f"Tax row {i} ({label}): a fixed charge can't be included in the price.")
    return problems


def _rate(tax: Tax, line: Line):
    rate = line.tax_rates.get(tax.account_head, tax.rate)
    return rate if rate == NOT_APPLICABLE else dec(rate)


def _nets(line: Line, amount: Decimal, rules: Rules) -> tuple[Decimal, Decimal]:
    """(rounded net, unrounded net) of a line after removing inclusive taxes."""
    if not any(t.inclusive for t in rules.taxes):
        return amount, amount
    fractions, running = [], []
    per_qty = ZERO
    for tax in rules.taxes:
        fraction = ZERO
        rate = _rate(tax, line)
        if tax.inclusive and rate != NOT_APPLICABLE:
            if tax.charge_type == "On Net Total":
                fraction = rate / HUNDRED
            elif tax.charge_type == "On Previous Row Amount":
                fraction = rate / HUNDRED * fractions[tax.row_id - 1]
            elif tax.charge_type == "On Previous Row Total":
                fraction = rate / HUNDRED * running[tax.row_id - 1]
            elif tax.charge_type == "On Item Quantity":
                per_qty += rate * line.qty
        fractions.append(fraction)
        running.append((running[-1] if running else Decimal(1)) + fraction)
    raw = (amount - per_qty) / (1 + sum(fractions, ZERO))
    return rnd(raw, rules.places), raw


def calculate(lines: list[Line], rules: Rules) -> Totals:
    places = rules.places
    amounts = [rnd(line.qty * line.rate, places) for line in lines]
    total = sum(amounts, ZERO)
    nets = [_nets(line, amount, rules) for line, amount in zip(lines, amounts)]
    net_total = sum((n for n, _ in nets), ZERO)

    sums = [ZERO] * len(rules.taxes)
    for line, (net, raw_net) in zip(lines, nets):
        row_amounts, row_totals = [], []
        for tax in rules.taxes:
            rate = _rate(tax, line)
            if tax.charge_type == "Actual":
                value = net * rnd(tax.amount, places) / net_total if net_total else ZERO
            elif rate == NOT_APPLICABLE:
                value = ZERO
            elif tax.charge_type == "On Net Total":
                use_raw = tax.inclusive and rules.unrounded_inclusive_net
                value = rate / HUNDRED * (raw_net if use_raw else net)
            elif tax.charge_type == "On Previous Row Amount":
                value = rate / HUNDRED * row_amounts[tax.row_id - 1]
            elif tax.charge_type == "On Previous Row Total":
                value = rate / HUNDRED * row_totals[tax.row_id - 1]
            else:
                value = rate * line.qty
            row_amounts.append(value)
            row_totals.append((row_totals[-1] if row_totals else net) + value)
            sums[len(row_amounts) - 1] += value

    rows, running = [], net_total
    for tax, value in zip(rules.taxes, sums):
        value = rnd(tax.amount if tax.charge_type == "Actual" and lines else value, places)
        running += value
        rows.append(TaxRow(tax.description or tax.account_head, tax.account_head, value, tax.inclusive))

    grand = running
    if any(t.inclusive for t in rules.taxes):
        extra = sum((r.amount for r in rows if not r.inclusive), ZERO)
        diff = total + extra - running
        # Rounding dust only, the same tolerance ERPNext uses.
        if abs(diff) <= Decimal(5).scaleb(-places):
            grand += diff

    rounded = _round_total(grand, rules) if rules.round_total else ZERO
    # ERPNext falls back to the grand total when the rounded total is zero.
    return Totals(total, net_total, rows, grand, rounded, rounded or grand)


def _round_total(value: Decimal, rules: Rules) -> Decimal:
    step = rules.smallest_fraction
    if not step:
        return rnd(rnd(value, 0), rules.places)
    rest = value % step
    return rnd(value + (step - rest if rest > step / 2 else -rest), rules.places)
