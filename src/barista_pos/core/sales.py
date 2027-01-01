"""Payments, finished sales, and what the Orders screen and ERPNext need from them."""

import json
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from . import loyalty as loyalty_cards
from .cart import Cart
from .orders import Change, Order, OrderError
from .totals import ZERO, rnd

SENDING_GRACE = timedelta(minutes=5)  # longer than ERPNext lets one request run


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def quick_cash(due: Decimal) -> list[Decimal]:
    """The exact amount, then what a customer is likely to hand over."""
    notes = (Decimal(n) for n in (50, 100, 500, 1000))
    ups = {(due / n).to_integral_value("ROUND_CEILING") * n for n in notes}
    return [due, *sorted(u for u in ups if u > due)[:4]]


def build_sale(
    order: Order, cart: Cart, payments: list[dict], names: dict, profile: dict, loyalty: dict | None = None,
) -> dict:
    """Everything about the sale as plain JSON values, so later changes to data can't alter it.

    `names` holds register, register_name, cashier, table, server and number. `loyalty` is from loyalty.for_sale.
    """
    t = cart.totals()
    # Cash is given back. What is left on a gift certificate isn't.
    over = lambda cash: sum(  # noqa: E731
        (Decimal(p["tendered"]) - Decimal(p["amount"]) for p in payments if (p["type"] == "Cash") == cash), ZERO
    )
    from_erpnext = "downloaded_at" in profile
    return {
        "uuid": order.uuid, "order_type": order.order_type, "customer_name": order.customer_name, **names,
        "opened_at": datetime.fromisoformat(order.opened_at).astimezone().isoformat(timespec="seconds"),
        "currency": profile.get("currency") or "", "symbol": profile.get("symbol") or "",
        "lines": [
            {
                "item_code": x.item_code, "name": x.name, "uom": x.uom, "qty": f"{x.qty.normalize():f}",
                "rate": str(x.rate), "amount": str(rnd(x.qty * x.rate)),
            }
            for x in cart.lines
        ],
        "net_total": str(t.net_total),
        "taxes": [
            {"description": r.description, "account_head": r.account_head, "amount": str(r.amount), "inclusive": r.inclusive}
            for r in t.taxes
        ],
        "total": str(rnd(t.payable)),
        "payments": [{k: p[k] for k in ("mode", "type", "amount", "tendered", "reference")} for p in payments],
        "change": str(rnd(over(True))),
        "unused": str(rnd(over(False))),
        "loyalty": loyalty,
        "erpnext": {
            "pos_profile": profile["name"], "company": profile["company"], "customer": profile["customer"],
            "price_list": profile["price_list"], "currency": profile["currency"], "warehouse": profile["warehouse"],
            "update_stock": profile["update_stock"], "taxes_and_charges": profile["taxes_and_charges"],
            "round_total": profile["round_total"],
        } if from_erpnext else None,
    }


class SalesStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # Payments towards an open order

    def payments(self, order_id: int) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM payments WHERE order_id = ? ORDER BY id", (order_id,))
        return [dict(r) for r in rows]

    def add_payment(
        self, order_id: int, mode: str, kind: str, amount: Decimal, tendered: Decimal | None = None,
        reference: str = "", status: str = "taken", points: int = 0,
    ) -> int:
        with self.conn:
            return self.conn.execute(
                "INSERT INTO payments (order_id, mode, type, amount, tendered, reference, status, points, taken_at) "
                "SELECT id, ?, ?, ?, ?, ?, ?, ?, ? FROM orders WHERE id = ? AND status = 'open'",
                (
                    mode, kind, str(amount), str(amount if tendered is None else tendered), reference, status,
                    points, _now(), order_id,
                ),
            ).lastrowid

    def gift_used(self, reference: str) -> str | None:
        """Where a gift certificate was used before, if it was."""
        row = self.conn.execute(
            "SELECT o.receipt_no FROM payments p JOIN orders o ON o.id = p.order_id "
            "WHERE p.type = 'Gift' AND p.reference = ? COLLATE NOCASE AND o.status <> 'cancelled'", (reference,)
        ).fetchone()
        return (row["receipt_no"] or "this sale") if row else None

    def settle(self, payment_id: int, status: str, reference: str = "") -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE payments SET status = ?, reference = ? WHERE id = ?", (status, reference, payment_id)
            )

    def drop_payment(self, payment_id: int) -> None:
        with self.conn:
            self.conn.execute(
                "DELETE FROM payments WHERE id = ? AND order_id IN (SELECT id FROM orders WHERE status = 'open')",
                (payment_id,),
            )

    # Finishing

    def complete(self, order_id: int, register_id: int, sale: dict) -> dict:
        """Close the order with the next receipt number, all or nothing. Returns the stored sale."""
        with self.conn:
            self.conn.execute("UPDATE registers SET last_receipt = last_receipt + 1 WHERE id = ?", (register_id,))
            paid = self.payments(order_id)
            if any(p["status"] != "taken" for p in paid):
                raise OrderError("A card payment is still open.")
            if sum((Decimal(p["amount"]) for p in paid), ZERO) != Decimal(sale["total"]):
                raise OrderError("The payments don't add up to the total.")
            register = self.conn.execute("SELECT code, last_receipt FROM registers WHERE id = ?", (register_id,)).fetchone()
            number = register["last_receipt"]
            # A code can have been used by another register before.
            while self.conn.execute(
                "SELECT 1 FROM orders WHERE receipt_no = ?", (receipt := f"{register['code']}-{number:06d}",)
            ).fetchone():
                number += 1
            closed = _now()
            sale = {
                "receipt_no": receipt, **sale,
                "closed_at": datetime.fromisoformat(closed).astimezone().isoformat(timespec="seconds"),
            }
            if sale.get("loyalty") and sale["loyalty"]["source"] == "local":
                left = loyalty_cards.book(self.conn, order_id, sale["loyalty"])
                if left < sale["loyalty"]["earned"]:
                    raise OrderError("The loyalty card doesn't have that many points any more. Remove that payment.")
                sale["loyalty"] = {**sale["loyalty"], "balance": left}
            self.conn.execute("UPDATE registers SET last_receipt = ? WHERE id = ?", (number, register_id))
            done = self.conn.execute(
                "UPDATE orders SET status = 'paid', closed_at = ?, receipt_no = ?, sale = ?, total = ? "
                "WHERE id = ? AND status = 'open'",
                (closed, receipt, json.dumps(sale, ensure_ascii=False), sale["total"], order_id),
            )
            if done.rowcount != 1:
                raise OrderError("That order is already closed.")
        return sale

    def kitchen_pending(self, order_id: int) -> list[Change]:
        """What the kitchen was never told about a finished order."""
        rows = self.conn.execute(
            "SELECT l.id, l.name, l.qty, l.sent_qty FROM order_lines l JOIN orders o ON o.id = l.order_id "
            "WHERE o.id = ? AND o.order_type <> 'retail' AND CAST(l.qty AS REAL) <> CAST(l.sent_qty AS REAL) "
            "ORDER BY l.id", (order_id,),
        )
        return [
            Change(r["id"], r["name"], Decimal(r["qty"]) - Decimal(r["sent_qty"]), Decimal(r["qty"])) for r in rows
        ]

    # Finding

    def _where(self, f: dict) -> tuple[str, list]:
        """Filters: from and to (local dates), text, register, cashier, server, order_type, mode, sent.

        sent is yes, no, or open for those not sent and those whose invoice may still be a draft.
        """
        where, args = ["o.status = 'paid'"], []

        def day(d: date) -> str:
            return datetime.combine(d, time()).astimezone(timezone.utc).isoformat(timespec="seconds")

        if f.get("from"):
            where.append("o.closed_at >= ?")
            args.append(day(f["from"]))
        if f.get("to"):
            where.append("o.closed_at < ?")
            args.append(day(f["to"] + timedelta(days=1)))
        for key in ("register", "cashier", "server", "order_type"):
            if f.get(key):
                where.append(f"json_extract(o.sale, '$.{key}') = ?")
                args.append(f[key])
        if f.get("mode"):
            where.append("EXISTS (SELECT 1 FROM payments p WHERE p.order_id = o.id AND p.mode = ?)")
            args.append(f["mode"])
        if f.get("sent"):
            where.append({"yes": "o.erpnext_name <> ''", "no": "o.erpnext_name = ''", "open": "o.erpnext_done = 0"}[f["sent"]])
        if f.get("text"):
            where.append("(instr(lower(o.receipt_no), lower(?)) OR instr(lower(o.customer_name), lower(?)))")
            args += [f["text"]] * 2
        return " AND ".join(where), args

    def find(self, filters: dict, limit: int = -1) -> list[dict]:
        """Newest first. Each is the stored sale plus its id and what ERPNext made of it."""
        where, args = self._where(filters)
        rows = self.conn.execute(
            "SELECT o.id, o.sale, o.erpnext_name, o.send_note, o.send_started_at FROM orders o "
            f"WHERE {where} ORDER BY o.closed_at DESC, o.id DESC LIMIT ?", (*args, limit),
        )
        return [
            {
                "id": r["id"], **json.loads(r["sale"]), "erpnext_name": r["erpnext_name"],
                "send_note": r["send_note"], "send_started_at": r["send_started_at"],
            }
            for r in rows
        ]

    def get(self, order_id: int) -> dict | None:
        row = self.conn.execute("SELECT sale FROM orders WHERE id = ? AND status = 'paid'", (order_id,)).fetchone()
        return json.loads(row["sale"]) if row else None

    def summary(self, filters: dict) -> dict:
        where, args = self._where(filters)
        rows = self.conn.execute(f"SELECT o.total, o.erpnext_name, o.erpnext_done FROM orders o WHERE {where}", args).fetchall()
        modes: dict[str, Decimal] = {}
        for r in self.conn.execute(
            f"SELECT p.mode, p.amount FROM payments p JOIN orders o ON o.id = p.order_id WHERE {where}", args
        ):
            modes[r["mode"]] = modes.get(r["mode"], ZERO) + Decimal(r["amount"])
        return {
            "count": len(rows), "total": sum((Decimal(r["total"]) for r in rows), ZERO),
            "unsent": sum(not r["erpnext_name"] for r in rows), "modes": modes,
            "drafts": sum(bool(r["erpnext_name"]) and not r["erpnext_done"] for r in rows),
        }

    def values(self, key: str) -> list[str]:
        """What a filter can be set to."""
        if key == "mode":
            sql = "SELECT DISTINCT mode AS v FROM payments"
        else:
            sql = f"SELECT DISTINCT json_extract(sale, '$.{key}') AS v FROM orders WHERE status = 'paid'"
        return sorted((r["v"] for r in self.conn.execute(sql) if r["v"]), key=str.casefold)

    # Sending

    def sending(self, order_ids: list[int]) -> None:
        with self.conn:
            self.conn.executemany(
                "UPDATE orders SET send_started_at = ? WHERE id = ?", [(_now(), i) for i in order_ids]
            )

    def not_sent(self, order_ids: list[int], note: str = "") -> None:
        """ERPNext definitely didn't keep these."""
        with self.conn:
            self.conn.executemany(
                "UPDATE orders SET send_started_at = NULL, send_note = ? WHERE id = ? AND erpnext_name = ''",
                [(note, i) for i in order_ids],
            )

    def sent(self, order_id: int, erpnext_name: str, note: str = "", done: bool = False) -> None:
        """`done` once its invoice needs nothing more."""
        with self.conn:
            self.conn.execute(
                "UPDATE orders SET erpnext_name = ?, send_started_at = NULL, send_note = ?, erpnext_done = ? WHERE id = ?",
                (erpnext_name, note, done, order_id),
            )


def maybe_running(sale: dict) -> bool:
    """Whether an unanswered request for this sale could still be working in ERPNext."""
    started = sale["send_started_at"]
    return bool(started) and datetime.now(timezone.utc) - datetime.fromisoformat(started) < SENDING_GRACE


def export(sales: list[dict], filters: dict) -> dict:
    hidden = ("id", "send_note", "send_started_at")
    return {
        "format": "barista-pos-sales", "version": 1,
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "filters": {k: str(v) for k, v in filters.items() if v},
        "count": len(sales), "total": str(sum((Decimal(s["total"]) for s in sales), ZERO)),
        "sales": [{k: v for k, v in s.items() if k not in hidden} for s in reversed(sales)],
    }
