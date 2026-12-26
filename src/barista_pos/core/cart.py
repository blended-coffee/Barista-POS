from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .totals import Line, Rules, Totals, calculate


class CartError(Exception):
    """Message is shown to the cashier."""


@dataclass
class CartLine:
    item_code: str
    name: str
    uom: str
    rate: Decimal
    qty: Decimal = Decimal(1)
    tax_rates: dict = field(default_factory=dict)
    sent_qty: Decimal = Decimal(0)  # already printed in the kitchen
    id: int | None = None  # set once saved


class Cart:
    def __init__(self, rules: Rules | None = None):
        self.rules = rules or Rules()
        self.lines: list[CartLine] = []
        # Removed lines the kitchen has yet to be told about.
        self.voided: list[CartLine] = []

    def add(self, item: dict) -> int:
        """Add one of a catalog item and return its row."""
        if item["tracked"]:
            raise CartError(f"{item['name']} needs a serial or batch number, which this POS can't sell yet.")
        if item["rate"] is None:
            raise CartError(f"{item['name']} has no price. Set one in ERPNext, then press Sync ERPNext.")
        for row, line in enumerate(self.lines):
            if (line.item_code, line.uom, line.rate) == (item["item_code"], item["uom"], item["rate"]):
                line.qty += 1
                return row
        for line in self.voided:
            if (line.item_code, line.uom, line.rate) == (item["item_code"], item["uom"], item["rate"]):
                self.voided.remove(line)
                line.qty = Decimal(1)
                self.lines.append(line)
                return len(self.lines) - 1
        self.lines.append(
            CartLine(item["item_code"], item["name"], item["uom"], item["rate"], tax_rates=item["tax_rates"])
        )
        return len(self.lines) - 1

    @staticmethod
    def parse_qty(qty) -> Decimal:
        try:
            value = Decimal(str(qty).strip())
        except InvalidOperation:
            raise CartError("Enter the quantity as a number.") from None
        if not value.is_finite() or value < 0 or value > 99999:
            raise CartError("Enter a quantity from 0 to 99,999.")
        return value

    def set_qty(self, row: int, qty) -> None:
        value = self.parse_qty(qty)
        if value == 0:
            line = self.lines.pop(row)
            line.qty = value
            if line.sent_qty:
                self.voided.append(line)
        else:
            self.lines[row].qty = value

    def change_qty(self, row: int, step: int) -> None:
        self.set_qty(row, max(self.lines[row].qty + step, Decimal(0)))

    def clear(self) -> None:
        self.lines.clear()
        self.voided.clear()

    def totals(self) -> Totals:
        return calculate([Line(x.qty, x.rate, x.tax_rates) for x in self.lines], self.rules)
