"""Orders for the kitchen display. They wait in the database until barista_app has them."""

import json
import uuid
from datetime import datetime, timezone

from PySide6.QtCore import Property, QObject, QThreadPool, QTimer, Signal, Slot

from ..core.orders import Change, Order
from ..erpnext.client import ERPNextClient, ERPNextError
from ..erpnext.kitchen import check, send_orders

BATCH = 50


class KitchenLink(QObject):
    changed = Signal()

    def __init__(self, backend):
        super().__init__(backend)
        self.b = backend
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self._sending = self._failing = self._testing = False
        self._timer = QTimer(self, interval=5_000)
        self._timer.timeout.connect(self.send_waiting)
        self._timer.start()

    @property
    def on(self) -> bool:
        s = self.b.settings
        return bool(s.use_erpnext and s.kitchen_display and s.site_url and s.pos_profile)

    @Property(int, notify=changed)
    def waiting(self):
        return self.b.db.conn.execute(
            "SELECT COUNT(*) FROM kitchen_outbox WHERE register_id IS ?", (self.b.settings.id,)
        ).fetchone()[0]

    @Property(bool, notify=changed)
    def testing(self):
        return self._testing

    def request(self, order: Order, changes: list[Change], table: str, server: str) -> dict | None:
        """What to tell the kitchen, or None if there is no display. Made before the order can change again."""
        if not self.on or not changes:
            return None
        marks = ",".join("?" * len(changes))
        items = {r["id"]: r for r in self.b.db.conn.execute(
            f"SELECT l.id, l.item_code, i.item_group FROM order_lines l LEFT JOIN items i USING (item_code) WHERE l.id IN ({marks})",
            [c.line_id for c in changes],
        )}
        return {
            "id": uuid.uuid4().hex, "order_id": order.uuid, "pos_profile": self.b.settings.pos_profile,
            "order_type": order.order_type, "table": table, "customer_name": order.customer_name, "server": server,
            "sent_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "lines": [
                {
                    "line_id": str(c.line_id), "item_code": items[c.line_id]["item_code"], "name": c.name,
                    "item_group": items[c.line_id]["item_group"] or "", "qty": f"{c.qty.normalize():f}",
                }
                for c in changes
            ],
        }

    @Slot()
    def send_waiting(self) -> None:
        if self._sending or not self.on:
            return
        s = self.b.settings
        rows = self.b.db.conn.execute(
            "SELECT body FROM kitchen_outbox WHERE register_id IS ? ORDER BY id LIMIT ?", (s.id, BATCH)
        ).fetchall()
        if not rows:
            return
        requests = [json.loads(r["body"]) for r in rows]
        site, key, get_secret = s.site_url, s.api_key, s.get_secret

        def work(_):
            with ERPNextClient(site, key, get_secret()) as client:
                return requests, send_orders(client, requests)

        self._sending = True
        self.b.start_job(self.pool, work, self._sent, self._failed)

    @Slot(object)
    def _sent(self, result) -> None:
        requests, answers = result
        self._sending = False
        conn = self.b.db.conn
        for r in requests:
            answer = answers.get(r["id"])
            if answer is None:
                continue
            with conn:
                conn.execute("DELETE FROM kitchen_outbox WHERE request_id = ?", (r["id"],))
                new = answer["number"] and conn.execute(
                    "UPDATE orders SET number = ? WHERE uuid = ? AND number = ''", (answer["number"], r["order_id"])
                ).rowcount
            who = f"Table {r['table']}" if r["table"] else r["customer_name"] or "To Go"
            if answer["reason"]:
                self.b.message.emit("bad", f"{who} isn't on the kitchen display. Tell the kitchen. {answer['reason']}")
            elif new:
                self.b.message.emit("info", f"{who} is order {answer['number']}.")
        if self._failing:
            self._failing = False
            self.b.message.emit("good", "The kitchen display is connected again. Waiting orders were sent.")
        self.changed.emit()
        if answers and self.waiting:
            self.send_waiting()

    @Slot(str)
    def _failed(self, text: str) -> None:
        self._sending = False
        if not self._failing:  # said once, not every few seconds
            self._failing = True
            self.b.message.emit("bad", f"Orders aren't reaching the kitchen display. They are sent when it works again. {text}")
        self.changed.emit()

    @Slot()
    def test(self) -> None:
        s = self.b.settings
        if self._testing:
            return
        if not (s.use_erpnext and s.site_url and s.pos_profile):
            self.b.message.emit("bad", "Connect to ERPNext and choose a POS Profile first.")
            return
        site, key, get_secret, profile = s.site_url, s.api_key, s.get_secret, s.pos_profile

        def work(_):
            try:
                with ERPNextClient(site, key, get_secret()) as client:
                    return "good", f"Connected to barista_app {check(client, profile)}. Orders can be sent."
            except ERPNextError as e:
                return "bad", str(e)

        self._testing = True
        self.changed.emit()
        self.b.start_job(self.pool, work, self._tested, self._test_failed)

    @Slot(object)
    def _tested(self, result) -> None:
        self._testing = False
        self.changed.emit()
        self.b.message.emit(*result)

    @Slot(str)
    def _test_failed(self, text: str) -> None:
        self._tested(("bad", text))
