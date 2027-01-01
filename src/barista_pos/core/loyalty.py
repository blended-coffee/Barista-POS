"""Loyalty cards. Points are kept here for the shop's own cards, and in ERPNext for its customers'.

The card on an order is a dict: source (local or erpnext), card, holder, value of a point, and
 - local: id, spend (how much has to be spent for a point)
 - erpnext: customer, program, points as ERPNext last said, online (whether it just said so), note
"""

import json
import sqlite3
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal

from .totals import ZERO

MODE = "Loyalty points"  # how a payment with points is listed
POINTS = "Points"  # and its type
RULES = {"spend": "100", "value": "1"}  # until the shop chooses


def worth(points: int, value: Decimal) -> Decimal:
    return (points * value).quantize(Decimal("0.01"), ROUND_DOWN)


def usable(points: int, value: Decimal, due: Decimal) -> int:
    """How many whole points can go towards what is left to pay."""
    if value <= 0 or due <= 0:
        return 0
    most = max(0, min(points, int(due / value)))
    return most if worth(most, value) else 0


def ending(card: str) -> str:
    """Enough to recognise a card on paper that anyone may pick up."""
    return f"ending {card[-4:]}" if len(card) > 4 else card


def for_sale(card: dict, payments: list[dict], total: Decimal, zero_mode: str) -> dict:
    """What the finished sale keeps. `zero_mode` is for ERPNext, which wants a payment mode even if points paid it all."""
    with_points = [p for p in payments if p["type"] == POINTS]
    amount = sum((Decimal(p["amount"]) for p in with_points), ZERO)
    out = {
        "source": card["source"], "card": card["card"], "holder": card["holder"],
        "used": sum(p["points"] for p in with_points), "amount": str(amount),
    }
    if card["source"] == "erpnext":
        return {**out, "customer": card["customer"], "program": card["program"], "zero_mode": zero_mode}
    return {**out, "card_id": card["id"], "earned": int((total - amount) / Decimal(card["spend"]))}


class LoyaltyStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def rules(self) -> dict:
        row = self.conn.execute("SELECT value FROM meta WHERE key = 'loyalty_rules'").fetchone()
        return json.loads(row["value"]) if row else dict(RULES)

    def find(self, number: str) -> dict | None:
        """One of the shop's own cards, active or not."""
        row = self.conn.execute("SELECT * FROM loyalty_cards WHERE name = ? COLLATE NOCASE", (number,)).fetchone()
        if not row:
            return None
        return {
            "source": "local", "id": row["id"], "card": row["name"], "holder": row["holder"],
            "active": bool(row["active"]), **self.rules(),
        }

    # The card on an order

    def attach(self, order_id: int, card: dict | None) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE orders SET loyalty = ? WHERE id = ? AND status = 'open'",
                (json.dumps(card, ensure_ascii=False) if card else None, order_id),
            )

    def card(self, order_id: int) -> dict | None:
        row = self.conn.execute("SELECT loyalty FROM orders WHERE id = ?", (order_id,)).fetchone()
        return json.loads(row["loyalty"]) if row and row["loyalty"] else None

    # Points

    def _taken(self, key: str, value, status: str) -> int:
        """Points used on this computer that the balance doesn't show yet."""
        return self.conn.execute(
            "SELECT COALESCE(SUM(p.points), 0) FROM payments p JOIN orders o ON o.id = p.order_id "
            f"WHERE p.type = '{POINTS}' AND json_extract(o.loyalty, '$.{key}') = ? AND {status}", (value,),
        ).fetchone()[0]

    def available(self, card: dict) -> int:
        if card["source"] == "local":
            return max(0, balance(self.conn, card["id"]) - self._taken("id", card["id"], "o.status = 'open'"))
        if not card["online"]:
            return 0
        # Once ERPNext has the invoice, even as a draft, barista_app subtracts them.
        unsent = "(o.status = 'open' OR (o.status = 'paid' AND o.erpnext_name = ''))"
        return max(0, card["points"] - self._taken("customer", card["customer"], unsent))

    # ERPNext's cards that were used here before, so they can earn points without a connection

    def remember(self, card: dict) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO erpnext_cards (card, holder, customer, program) VALUES (?, ?, ?, ?)",
                (card["card"], card["holder"], card["customer"], card["program"]),
            )

    def forget(self, number: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM erpnext_cards WHERE card = ?", (number,))

    def remembered(self, number: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM erpnext_cards WHERE card = ?", (number,)).fetchone()
        return {"source": "erpnext", **dict(row), "points": 0, "value": "0", "online": False, "note": ""} if row else None


def balance(conn: sqlite3.Connection, card_id: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(points), 0) FROM loyalty_entries WHERE card_id = ?", (card_id,)).fetchone()[0]


def book(conn: sqlite3.Connection, order_id: int, loyalty: dict) -> int:
    """Write down what a sale used and earned, inside the caller's transaction. Returns the new balance."""
    for points in (-loyalty["used"], loyalty["earned"]):
        if points:
            conn.execute(
                "INSERT INTO loyalty_entries (card_id, order_id, points, created_at) VALUES (?, ?, ?, ?)",
                (loyalty["card_id"], order_id, points, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
    return balance(conn, loyalty["card_id"])
