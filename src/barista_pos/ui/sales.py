"""The Orders screen: finished sales, receipts, the JSON file and sending to ERPNext."""

import json
import os
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Property, QObject, QThreadPool, QUrl, Signal, Slot

from ..core.loyalty import ending
from ..core.sales import SalesStore, export
from ..db import Database
from ..erpnext.client import ERPNextClient
from ..erpnext.push import send_sales
from ..hardware.printer import PrinterError, send
from ..hardware.tickets import INIT, OFFICE, OPEN_DRAWER, Row, receipt, render

SHOWN = 300
TYPES = {"retail": "Retail", "dine_in": "Dine in", "to_go": "To Go"}


class SalesDesk(QObject):
    changed = Signal()

    def __init__(self, backend):
        super().__init__(backend)
        self.b = backend
        self.store = SalesStore(backend.db.conn)
        self.printers = QThreadPool(self)
        self.printers.setMaxThreadCount(1)
        self._filters: dict = {}
        self._period = ""
        self._rows: list[dict] = []
        self._summary = self.store.summary({"text": "\0"})
        self._set_period("today")

    # Filters

    def _set_period(self, name: str) -> None:
        today = date.today()
        start, end = {
            "today": (today, today),
            "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
            "week": (today - timedelta(days=6), today),
            "all": (None, None),
        }[name]
        self._period = name
        self._filters |= {"from": start, "to": end}

    @Slot(str)
    def setPeriod(self, name: str) -> None:
        self._set_period(name)
        self.reload()

    @Slot(str, str, result=str)
    def setDates(self, start: str, end: str) -> str:
        """Returns what's wrong, or nothing."""
        try:
            first, last = (date.fromisoformat(t.strip()) if t.strip() else None for t in (start, end))
        except ValueError:
            return "Write dates like 2026-12-31."
        if first and last and first > last:
            return "The first date is after the last."
        self._period = ""
        self._filters |= {"from": first, "to": last}
        self.reload()
        return ""

    @Slot(str, str)
    def setFilter(self, key: str, value: str) -> None:
        self._filters[key] = value.strip()
        self.reload()

    @Slot(str, result="QVariantList")
    def choices(self, key: str):
        fixed = {
            "sent": [("no", "Not sent"), ("yes", "Sent")],
            "order_type": [(k, TYPES[k]) for k in ("dine_in", "to_go", "retail")],
        }
        options = fixed.get(key) or [(v, v) for v in self.store.values(key)]
        return [{"id": "", "name": "All", "note": ""}, *({"id": i, "name": n, "note": ""} for i, n in options)]

    @Property("QVariantMap", notify=changed)
    def filters(self):
        f = self._filters
        shown = {k: f.get(k) or "" for k in ("text", "register", "cashier", "server", "order_type", "mode", "sent")}
        return {
            **shown, "period": self._period,
            "from": f["from"].isoformat() if f["from"] else "", "to": f["to"].isoformat() if f["to"] else "",
        }

    # List

    @Slot()
    def reload(self) -> None:
        if self._period:
            self._set_period(self._period)  # the app may have been open since yesterday
        if not self.b.settings.use_erpnext:
            self._filters["sent"] = ""  # its button isn't shown
        self._rows = self.store.find(self._filters, SHOWN)
        self._summary = self.store.summary(self._filters)
        self.changed.emit()

    @Property("QVariantList", notify=changed)
    def rows(self):
        return [
            {
                "id": r["id"], "receipt": r["receipt_no"], "time": r["closed_at"][11:16], "day": r["closed_at"][:10],
                "who": self._who(r), "modes": ", ".join(dict.fromkeys(p["mode"] for p in r["payments"])),
                "total": self.b.money(Decimal(r["total"])),
                "state": ("Check" if r["send_note"] else "Sent") if r["erpnext_name"] else "Held" if r["send_note"] else "",
            }
            for r in self._rows
        ]

    @staticmethod
    def _who(sale: dict) -> str:
        if sale["order_type"] == "retail":
            return sale["cashier"]
        place = f"Table {sale['table']}" if sale["order_type"] == "dine_in" else "To Go"
        return " ".join(x for x in (place, sale["customer_name"]) if x)

    @Property("QVariantMap", notify=changed)
    def summary(self):
        s = self._summary
        return {
            "count": s["count"], "total": self.b.money(s["total"], True), "unsent": s["unsent"],
            "drafts": s["drafts"] if self.b.settings.submit_sales else 0,
            "modes": [{"mode": m, "amount": self.b.money(a)} for m, a in sorted(s["modes"].items())],
            "more": max(0, s["count"] - SHOWN),
        }

    @Slot(int, result="QVariantMap")
    def detail(self, order_id: int):
        sale = next((r for r in self._rows if r["id"] == order_id), None)
        if not sale:
            return {}
        money = lambda text: self.b.money(Decimal(text))  # noqa: E731
        return {
            "id": sale["id"], "receipt": sale["receipt_no"], "when": sale["closed_at"][:16].replace("T", " "),
            "about": ", ".join(
                x for x in (
                    self._who(sale) if sale["order_type"] != "retail" else "", sale["server"] and f"Server {sale['server']}",
                    f"Cashier {sale['cashier']}", sale["register_name"],
                    f"Loyalty card {ending(sale['loyalty']['card'])}" if sale.get("loyalty") else "",
                ) if x
            ),
            "lines": [
                {"name": x["name"], "detail": f"{x['qty']} x {money(x['rate'])}", "amount": money(x["amount"])}
                for x in sale["lines"]
            ],
            "taxes": [
                {"label": t["description"] + (", included" if t["inclusive"] else ""), "amount": money(t["amount"])}
                for t in sale["taxes"]
            ],
            "total": self.b.money(Decimal(sale["total"]), True),
            "payments": [{"label": f"{p['mode']} {p['reference']}".strip(), "amount": money(p["tendered"])} for p in sale["payments"]],
            "change": money(sale["change"]) if Decimal(sale["change"]) else "",
            "unused": money(sale["unused"]) if Decimal(sale.get("unused", 0)) else "",
            "erpnext": sale["erpnext_name"], "note": sale["send_note"],
            "kitchen": bool(self.store.kitchen_pending(sale["id"])),
        }

    # Printing

    def _print(self, data, good: str, bad: str) -> None:
        s = self.b.settings
        kind, target = s.receipt_kind, s.receipt_target

        def work(_):
            try:
                send(kind, target, data)
            except PrinterError as e:
                return "bad", f"{bad} {e}"
            except Exception as e:
                return "bad", f"{bad} {type(e).__name__}: {e}"
            return "good", good

        self.b.start_job(self.printers, work, self._printed)

    @Slot(object)
    def _printed(self, result) -> None:
        if result[1]:
            self.b.message.emit(*result)

    def print_sale(self, sale: dict, drawer: bool = False, paper: bool = True, copy: bool = False) -> None:
        s = self.b.settings
        drawer = drawer and s.receipt_width != OFFICE  # an office printer has no drawer socket
        if not s.receipt_kind or not (drawer or paper):
            return
        data = receipt(sale, s.shop_name, s.receipt_footer, s.receipt_width, copy) if paper else b""
        if drawer:
            data = INIT + OPEN_DRAWER + data
        self._print(data, "", f"{sale['receipt_no']} is saved, but the receipt printer didn't work.")

    @Slot(int)
    def reprint(self, order_id: int) -> None:
        sale = self.store.get(order_id)
        if not self.b.settings.receipt_kind:
            self.b.message.emit("bad", "Set up a receipt printer in Setup first.")
        elif sale:
            self.print_sale(sale, copy=True)

    @Slot(int)
    def reprintKitchen(self, order_id: int) -> None:
        changes = self.store.kitchen_pending(order_id)
        if changes:
            self.b.floor.print_paid(self.b.floor.store.load(order_id, "paid")[0], changes)

    @Slot()
    def testReceipt(self) -> None:
        s = self.b.settings
        rows = [Row(s.shop_name or "Barista POS", bold=True), Row("Receipt printer works")]
        self._print(render(rows, s.receipt_width), "Sent to the receipt printer. Check that it printed.", "The test didn't print.")

    @Slot()
    def openDrawer(self) -> None:
        self._print(INIT + OPEN_DRAWER, "", "The drawer didn't open.")

    # The file and ERPNext

    @Property(str, notify=changed)
    def fileName(self):
        f = self._filters
        days = "-to-".join(dict.fromkeys(d.isoformat() for d in (f["from"], f["to"]) if d))
        return f"sales-{days or 'all'}.json"

    @Slot(QUrl)
    def saveJson(self, url: QUrl) -> None:
        path = Path(url.toLocalFile())
        sales = self.store.find(self._filters)
        text = json.dumps(export(sales, self._filters), ensure_ascii=False, indent=2)
        part = path.with_name(path.name + ".part")
        try:
            part.write_text(text, "utf-8")
            os.replace(part, path)
        except OSError as e:
            self.b.message.emit("bad", f"Couldn't save the file: {e.strerror}")
            return
        self.b.message.emit("good", f"{len(sales):,} sales saved to {path.name}.")

    @Slot()
    def sendToERPNext(self) -> None:
        """Send every sale in the current filter that hasn't been sent, and submit those still drafts."""
        b, s = self.b, self.b.settings
        if b.demo:
            b.message.emit("info", "The demo never contacts ERPNext.")
            return
        profile = b.db.profile()
        if not s.use_erpnext or not profile or not s.api_key:
            b.message.emit("bad", "Connect to ERPNext in Setup and press Sync ERPNext first.")
            return
        try:
            secret = s.get_secret()
        except Exception as e:
            b.message.emit("bad", f"Couldn't use this computer's password store: {e}")
            return
        site, key, submit = s.site_url, s.api_key, s.submit_sales
        filters = {**self._filters, "sent": "open" if submit else "no"}

        def work(progress):
            db = Database(b.folder / "pos.db")
            try:
                store = SalesStore(db.conn)
                items = {r["item_code"] for r in db.conn.execute("SELECT item_code FROM items WHERE source = 'erpnext'")}
                # Including ones no longer offered: a sale may be older than the current profile.
                modes = {r["name"] for r in db.conn.execute("SELECT name FROM modes WHERE source = 'erpnext'")}
                with ERPNextClient(site, key, secret) as client:
                    # Oldest first, so ERPNext numbers them in order.
                    return send_sales(client, store, store.find(filters)[::-1], profile, items, modes, submit, progress)
            finally:
                db.close()

        b._start("Connecting", work, self._sent, self.reload)

    def _sent(self, r: dict) -> None:
        self.reload()
        parts = [f"{r[k]:,} {k}" for k in ("sent", "submitted") if r[k]]
        problems = [f"{r[k]:,} {label}" for k, label in (
            ("held", "held back"), ("refused", "refused by ERPNext"), ("different", "with a different total"),
            ("drafts", "couldn't be submitted"), ("gone", "no longer in ERPNext"),
        ) if r[k]]
        fine = not problems
        parts = parts + problems or ["Nothing left to send"]
        self.b.message.emit("good" if fine else "bad", ", ".join(parts) + ("." if fine else ". Open them to see why."))
