"""Hospitality orders: held open on a table or as To Go, and what the kitchen must be told."""

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from .cart import Cart, CartLine

DINE_IN, TO_GO, RETAIL = "dine_in", "to_go", "retail"


class OrderError(Exception):
    """Message is shown to the user."""


@dataclass
class Order:
    order_type: str
    table_id: int | None = None
    server_id: int | None = None
    cashier_id: int | None = None
    customer_name: str = ""
    register_id: int | None = None
    id: int | None = None  # None until the first item is added
    uuid: str = field(default_factory=lambda: uuid.uuid4().hex)
    opened_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))


@dataclass
class Change:
    """One line of a kitchen ticket. Negative quantities are voids."""

    line_id: int
    name: str
    qty: Decimal
    now: Decimal  # the quantity the kitchen will know about once this prints


def kitchen_changes(cart: Cart, voids_only: bool = False) -> list[Change]:
    changes = [
        Change(line.id, line.name, line.qty - line.sent_qty, line.qty)
        for line in [*cart.lines, *cart.voided]
        if line.qty != line.sent_qty
    ]
    return [c for c in changes if c.qty < 0] if voids_only else changes


def check_ready(order: Order, cart: Cart) -> None:
    """Raise if the order can't be sent or paid yet."""
    if not order.server_id:
        raise OrderError("Choose a server first.")
    if order.order_type == DINE_IN and not order.table_id:
        raise OrderError("Choose a table first.")
    if not cart.lines and not cart.voided:
        raise OrderError("Add an item first.")


class OrderStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def count_open(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM orders WHERE status = 'open'").fetchone()[0]

    def open_orders(self) -> list[tuple[Order, list[CartLine]]]:
        """Tables and To Go. A retail sale is only stored while it is being paid."""
        ids = self.conn.execute(
            "SELECT id FROM orders WHERE status = 'open' AND order_type <> 'retail' ORDER BY opened_at, id"
        ).fetchall()
        return [self.load(r["id"]) for r in ids]

    def unfinished_retail(self, register_id: int) -> int | None:
        row = self.conn.execute(
            "SELECT id FROM orders WHERE status = 'open' AND order_type = 'retail' AND register_id = ?", (register_id,)
        ).fetchone()
        return row["id"] if row else None

    def discard(self, order_id: int) -> None:
        """Forget a retail sale nobody has paid towards."""
        with self.conn:
            self.conn.execute("DELETE FROM orders WHERE id = ? AND status = 'open' AND order_type = 'retail'", (order_id,))

    def load(self, order_id: int, status: str = "open") -> tuple[Order, list[CartLine]]:
        row = self.conn.execute(
            "SELECT id, uuid, order_type, table_id, server_id, cashier_id, customer_name, register_id, opened_at "
            "FROM orders WHERE id = ? AND status = ?",
            (order_id, status),
        ).fetchone()
        if not row:
            raise OrderError("That order is already closed.")
        lines = self.conn.execute(
            "SELECT id, item_code, name, uom, rate, qty, sent_qty, tax_rates FROM order_lines "
            "WHERE order_id = ? ORDER BY id",
            (order_id,),
        )
        return Order(**dict(row)), [
            CartLine(
                r["item_code"], r["name"], r["uom"], Decimal(r["rate"]), Decimal(r["qty"]),
                json.loads(r["tax_rates"]), Decimal(r["sent_qty"]), r["id"],
            )
            for r in lines
        ]

    def save(self, order: Order, cart: Cart) -> None:
        """Store the order and its lines together. An order left with nothing is closed."""
        lines = [*cart.lines, *cart.voided]
        if not lines and order.id is None:
            return
        values = (order.order_type, order.table_id, order.server_id, order.cashier_id, order.customer_name)
        order_id, new_ids = order.id, []
        try:
            with self.conn:
                if order_id is None:
                    order_id = self.conn.execute(
                        "INSERT INTO orders (order_type, table_id, server_id, cashier_id, customer_name, "
                        "uuid, opened_at, register_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (*values, order.uuid, order.opened_at, order.register_id),
                    ).lastrowid
                else:
                    self.conn.execute(
                        "UPDATE orders SET order_type = ?, table_id = ?, server_id = ?, cashier_id = ?, "
                        "customer_name = ? WHERE id = ? AND status = 'open'",
                        (*values, order_id),
                    )
                keep = [line.id for line in lines if line.id]
                marks = ",".join("?" * len(keep))
                self.conn.execute(
                    f"DELETE FROM order_lines WHERE order_id = ? AND id NOT IN ({marks})", (order_id, *keep)
                )
                for line in lines:
                    if line.id:
                        self.conn.execute(
                            "UPDATE order_lines SET qty = ?, sent_qty = ? WHERE id = ?",
                            (str(line.qty), str(line.sent_qty), line.id),
                        )
                    else:
                        cursor = self.conn.execute(
                            "INSERT INTO order_lines (order_id, item_code, name, uom, rate, qty, sent_qty, "
                            "tax_rates) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                order_id, line.item_code, line.name, line.uom, str(line.rate), str(line.qty),
                                str(line.sent_qty), json.dumps(line.tax_rates, default=str),
                            ),
                        )
                        new_ids.append((line, cursor.lastrowid))
                if not lines:
                    self._close(order_id, "cancelled")
        except sqlite3.IntegrityError as e:
            if "orders.table_id" in str(e):
                raise OrderError("That table already has an open order.") from None
            raise
        # Only once committed, so a failed save leaves the objects as they were.
        order.id = order_id if lines else None
        for line, line_id in new_ids:
            line.id = line_id
        if not lines:
            order.uuid = uuid.uuid4().hex

    def number(self, order_id: int) -> str:
        """The short number for the customer, once barista_app has given it one."""
        row = self.conn.execute("SELECT number FROM orders WHERE id = ?", (order_id,)).fetchone()
        return row["number"] if row else ""

    def _queue(self, register_id: int | None, request: dict | None) -> None:
        if request:
            self.conn.execute(
                "INSERT INTO kitchen_outbox (request_id, register_id, body) VALUES (?, ?, ?)",
                (request["id"], register_id, json.dumps(request)),
            )

    def queue(self, register_id: int | None, request: dict | None) -> None:
        with self.conn:
            self._queue(register_id, request)

    def mark_sent(
        self, order_id: int, changes: list[Change], register_id: int | None = None, request: dict | None = None
    ) -> None:
        """The kitchen has been told. `request` is for its display, stored at the same moment so it is told once."""
        with self.conn:
            self._queue(register_id, request)
            self.conn.executemany(
                "UPDATE order_lines SET sent_qty = ? WHERE id = ? AND order_id = ?",
                [(str(c.now), c.line_id, order_id) for c in changes],
            )
            # Voided lines have done their job. Compare as numbers: quantities are stored as text.
            self.conn.execute(
                "DELETE FROM order_lines WHERE order_id = ? AND CAST(qty AS REAL) = 0 "
                "AND CAST(sent_qty AS REAL) = 0",
                (order_id,),
            )
            left = self.conn.execute(
                "SELECT COUNT(*) FROM order_lines WHERE order_id = ?", (order_id,)
            ).fetchone()[0]
            if not left:
                self._close(order_id, "cancelled")

    def cancel(self, order_id: int) -> None:
        with self.conn:
            self._close(order_id, "cancelled")

    def _close(self, order_id: int, status: str) -> None:
        self.conn.execute(
            "UPDATE orders SET status = ?, closed_at = ? WHERE id = ? AND status = 'open'",
            (status, datetime.now(timezone.utc).isoformat(timespec="seconds"), order_id),
        )
