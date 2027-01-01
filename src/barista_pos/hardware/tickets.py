"""What goes on a receipt or kitchen ticket, and its bytes for ESC/POS printers.

A ticket is a list of rows. Receipt printers get them as ESC/POS; office printers get them
drawn on a page (see pages.py).
"""

import textwrap
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ..core.loyalty import ending

INIT = b"\x1b@\x1bt\x00"  # reset, then code page 437
CUT = b"\n\n\n\n\x1dV\x42\x00"
OPEN_DRAWER = b"\x1bp\x00\x19\xfa\x1bp\x01\x19\xfa"  # either pin; drawers are wired to one or the other
CENTER, LEFT = b"\x1ba\x01", b"\x1ba\x00"
NORMAL, TALL, BIG = 0x00, 0x01, 0x11  # ESC/POS character sizes
OFFICE = 0  # the paper width that means a full page on an office printer


@dataclass
class Row:
    left: str
    right: str = ""
    size: int = NORMAL
    bold: bool = False
    center: bool = False
    rule: bool = False


class Page(list):
    """Rows for an office printer."""


def encode(text: str) -> bytes:
    """Code page 437, replacing what the printer can't show with the closest letter."""
    out = b""
    for char in text:
        try:
            out += char.encode("cp437")
        except UnicodeEncodeError:
            plain = unicodedata.normalize("NFKD", char).encode("ascii", "ignore")
            out += plain or b"?"
    # Control characters in a name must not become printer commands.
    return bytes(b if b >= 32 else 32 for b in out)


def _row(row: Row, width: int) -> bytes:
    columns = width // (2 if row.size & 0x10 else 1)
    if row.rule:
        lines = ["-" * columns]
    elif row.right:
        # On one line, or with the left part wrapped above if they don't fit.
        room = columns - len(row.right) - 1
        lines = textwrap.wrap(row.left, room) or [""]
        lead = row.left[: len(row.left) - len(row.left.lstrip())]
        lines[0] = lead + lines[0].lstrip() if len(lead + lines[0].lstrip()) <= room else lines[0]
        lines[-1] = lines[-1].ljust(room) + " " + row.right
    else:
        lines = textwrap.wrap(row.left, columns) or [""]
    body = b"\n".join(encode(line) for line in lines)
    out = b"\x1d!" + bytes([row.size]) + b"\x1bE" + bytes([row.bold]) + body + b"\n"
    return CENTER + out + LEFT if row.center else out


def render(rows: list[Row], width: int) -> bytes | Page:
    """Ready to print: bytes for a receipt printer, or a Page if the paper is OFFICE."""
    if width == OFFICE:
        return Page(rows)
    return INIT + b"".join(_row(r, width) for r in rows) + CUT


def kitchen_ticket(
    heading: str, server: str, changes: list[tuple[str, Decimal]], when: datetime, width: int = 42
) -> bytes | Page:
    """Changes are (item name, quantity); a negative quantity is a void."""
    rows = [Row(heading, size=BIG, bold=True), Row(f"Server {server}   {when:%H:%M}"), Row("", rule=True)]
    for name, qty in changes:
        amount = f"{abs(qty).normalize():f}"
        void = qty < 0
        rows.append(Row(f"VOID {amount} x {name}" if void else f"{amount} x {name}", size=BIG if void else TALL, bold=True))
    return render(rows, width)


def receipt(sale: dict, shop: str, footer: str = "", width: int = 42, copy: bool = False) -> bytes | Page:
    """A customer receipt from a stored sale."""

    def money(text) -> str:
        return f"{Decimal(text):,.2f}"

    # Few receipt printers have ₱, but any office printer does.
    symbol = sale["symbol"] if width == OFFICE else ""
    when = datetime.fromisoformat(sale["closed_at"])
    rows = []
    if shop:
        rows.append(Row(shop, size=BIG, bold=True, center=True))
    if copy:
        rows.append(Row("COPY", bold=True, center=True))
    rows += [Row(sale["receipt_no"], f"{when:%Y-%m-%d %H:%M}"), Row(f"Cashier {sale['cashier']}")]
    if sale.get("number"):
        rows.append(Row(f"Order {sale['number']}", size=BIG, bold=True, center=True))
    if sale["order_type"] != "retail":
        place = f"Table {sale['table']}" if sale["order_type"] == "dine_in" else "To Go"
        rows += [Row(" ".join(x for x in (place, sale["customer_name"]) if x)), Row(f"Server {sale['server']}")]
    rows.append(Row("", rule=True))
    for line in sale["lines"]:
        rows += [Row(line["name"]), Row(f"  {line['qty']} x {money(line['rate'])}", money(line["amount"]))]
    rows.append(Row("", rule=True))
    if sale["taxes"]:
        rows.append(Row("Net", money(sale["net_total"])))
    rows += [
        Row(t["description"] + (", included" if t["inclusive"] else ""), money(t["amount"])) for t in sale["taxes"]
    ]
    rows.append(Row("Total", symbol + money(sale["total"]), size=BIG, bold=True))
    rows += [Row(f"{p['mode']} {p['reference']}".strip(), money(p["tendered"])) for p in sale["payments"]]
    if Decimal(sale["change"]):
        rows.append(Row("Change", money(sale["change"])))
    if Decimal(sale.get("unused", 0)):
        rows.append(Row("Gift certificate, not used", money(sale["unused"])))
    if card := sale.get("loyalty"):
        rows += [Row("", rule=True), Row(f"Loyalty card {ending(card['card'])}")]
        if card["source"] == "local":
            rows += [Row("Points earned", str(card["earned"])), Row("Points now", str(card["balance"]))]
    if footer:
        rows += [Row(""), Row(footer, center=True)]
    return render(rows, width)
