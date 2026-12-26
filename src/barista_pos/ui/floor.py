"""Hospitality: tables, To Go orders and the order being worked on."""

import sqlite3
from datetime import datetime, timezone
from decimal import Decimal

from PySide6.QtCore import Property, QObject, QThreadPool, QTimer, Signal, Slot

from ..core.cart import CartError
from ..core.orders import DINE_IN, TO_GO, Change, Order, OrderError, OrderStore, check_ready, kitchen_changes
from ..core.totals import Line, calculate
from ..hardware.printer import PrinterError, send
from ..hardware.tickets import kitchen_ticket


class Floor(QObject):
    changed = Signal()  # tables, open orders or servers
    orderChanged = Signal()
    opened = Signal()
    closed = Signal()
    confirmVoid = Signal(int, str, str)  # row, new quantity, question

    def __init__(self, backend):
        super().__init__(backend)
        self.b = backend
        self.store = OrderStore(backend.db.conn)
        self.order: Order | None = None
        self.printing: set[int] = set()
        self.printers = QThreadPool(self)
        self.printers.setMaxThreadCount(1)  # tickets come out in the order they were sent
        self._timer = QTimer(self, interval=30_000)
        self._timer.timeout.connect(self.changed)
        self._timer.start()

    # What the screens show

    @Property("QStringList", notify=changed)
    def areas(self):
        used = {t["area"] for t in self._tables()}
        return [a["name"] for a in self.b.records.names("areas") if a["name"] in used]

    def _tables(self) -> list[dict]:
        rows = self.b.db.conn.execute(
            "SELECT t.id, t.name, t.seats, a.name AS area FROM dining_tables t JOIN areas a ON a.id = t.area_id "
            "WHERE t.active = 1 ORDER BY a.position, a.name COLLATE NOCASE, t.name COLLATE NOCASE"
        )
        # T2 before T10
        return sorted(map(dict, rows), key=lambda t: (len(t["name"]), t["name"].lower()))

    def _summary(self, order: Order, lines) -> dict:
        shown = [x for x in lines if x.qty]
        total = calculate([Line(x.qty, x.rate, x.tax_rates) for x in shown], self.b.cart.rules).payable
        opened = datetime.fromisoformat(order.opened_at)
        minutes = max(0, int((datetime.now(timezone.utc) - opened).total_seconds() // 60))
        return {
            "orderId": order.id,
            "title": self._title(order),
            "server": self._name("servers", order.server_id),
            "time": f"{minutes // 60}:{minutes % 60:02d}",
            "total": self.b.money(total),
            "unsent": any(x.qty != x.sent_qty for x in lines),
        }

    @Property("QVariantList", notify=changed)
    def tables(self):
        taken = {o.table_id: self._summary(o, lines) for o, lines in self.store.open_orders() if o.table_id}
        return [{**t, "open": t["id"] in taken, **taken.get(t["id"], {})} for t in self._tables()]

    @Property("QVariantList", notify=changed)
    def toGo(self):
        return [self._summary(o, lines) for o, lines in self.store.open_orders() if not o.table_id]

    @Property("QVariantList", notify=changed)
    def freeTables(self):
        return [
            {"id": t["id"], "name": t["name"], "note": f"{t['area']}, {t['seats']} seats"}
            for t in self.tables if not t["open"]
        ]

    @Property("QVariantList", notify=changed)
    def servers(self):
        return [{**s, "note": ""} for s in self.b.records.names("servers")]

    @Property("QVariantMap", notify=orderChanged)
    def current(self):
        o = self.order
        if not o:
            return {"active": False, "dineIn": False, "table": "", "server": "", "customer": "", "unsent": False}
        return {
            "active": True,
            "dineIn": o.order_type == DINE_IN,
            "table": self._name("dining_tables", o.table_id),
            "server": self._name("servers", o.server_id),
            "customer": o.customer_name,
            "unsent": bool(kitchen_changes(self.b.cart)),
        }

    def _name(self, table: str, record_id) -> str:
        row = self.b.db.conn.execute(f"SELECT name FROM {table} WHERE id = ?", (record_id,)).fetchone()
        return row["name"] if row else ""

    def _title(self, order: Order) -> str:
        if order.order_type == DINE_IN:
            return f"Table {self._name('dining_tables', order.table_id)}"
        return order.customer_name or (f"To Go {order.id}" if order.id else "To Go")

    # Opening and leaving orders

    def _begin(self, order: Order, lines=()) -> None:
        self.order = order
        self.b.cart.clear()
        self.b.cart.lines = [x for x in lines if x.qty]
        self.b.cart.voided = [x for x in lines if not x.qty]
        self._show()
        self.opened.emit()
        self.b.pay.resume()

    def _show(self) -> None:
        self.b.refresh_cart()
        self.orderChanged.emit()
        self.changed.emit()

    def _new(self, order_type: str, table_id=None) -> None:
        servers = [s["id"] for s in self.b.records.names("servers")]
        if not servers:
            self.b.message.emit("bad", "Add a server in Data first.")
            return
        last = self.b.settings.last_server
        self._begin(
            Order(
                order_type, table_id, last if last in servers else None, self.b.cashier_id(),
                register_id=self.b.settings.id,
            )
        )

    @Slot(int)
    def openTable(self, table_id: int) -> None:
        row = self.b.db.conn.execute(
            "SELECT id FROM orders WHERE status = 'open' AND table_id = ?", (table_id,)
        ).fetchone()
        if row:
            self.openOrder(row["id"])
        else:
            self._new(DINE_IN, table_id)

    @Slot()
    def newToGo(self) -> None:
        self._new(TO_GO)

    @Slot(int)
    def openOrder(self, order_id: int) -> None:
        try:
            self._begin(*self.store.load(order_id))
        except OrderError as e:
            self.b.message.emit("bad", str(e))
            self.changed.emit()

    @Slot()
    def leave(self) -> None:
        """Back to the tables. The order is already saved."""
        self.order = None
        self.b.cart.clear()
        self._show()
        self.closed.emit()

    # Changing the current order

    def save(self) -> bool:
        try:
            self.store.save(self.order, self.b.cart)
        except OrderError as e:
            self.b.message.emit("bad", str(e))
        except sqlite3.Error as e:
            self.b.message.emit("bad", f"This order couldn't be saved: {e}")
        else:
            self._show()
            return True
        self._show()
        return False

    def _change(self, **values) -> None:
        if not self.order:
            return
        old = {k: getattr(self.order, k) for k in values}
        for k, v in values.items():
            setattr(self.order, k, v)
        if not self.save():
            for k, v in old.items():
                setattr(self.order, k, v)
            self._show()

    @Slot(int)
    def setServer(self, server_id: int) -> None:
        self.b.settings.last_server = server_id
        self.b.save_settings()
        self._change(server_id=server_id)

    @Slot(int)
    def moveTo(self, table_id: int) -> None:
        taken = self.b.db.conn.execute(
            "SELECT 1 FROM orders WHERE status = 'open' AND table_id = ? AND id IS NOT ?",
            (table_id, self.order.id if self.order else None),
        ).fetchone()
        if taken:
            self.b.message.emit("bad", "That table already has an open order.")
            return
        self._change(order_type=DINE_IN, table_id=table_id)

    @Slot()
    def setToGo(self) -> None:
        self._change(order_type=TO_GO, table_id=None)

    @Slot(str)
    def setCustomer(self, name: str) -> None:
        self._change(customer_name=name.strip()[:140])

    def set_qty(self, row: int, text) -> None:
        """Change a quantity, asking first if the kitchen already has more than that."""
        try:
            qty = self.b.cart.parse_qty(text)
        except CartError as e:
            self.b.message.emit("bad", str(e))
            self.b.refresh_cart()
            return
        line = self.b.cart.lines[row]
        if qty < line.qty and self._is_printing():
            self.b.refresh_cart()
        elif qty < line.sent_qty:
            self.b.refresh_cart()
            less = f"{(line.sent_qty - qty).normalize():f}"
            self.confirmVoid.emit(row, str(qty), f"The kitchen already has {less} × {line.name}. Void it?")
        else:
            self.b.cart.set_qty(row, qty)
            self.save()

    @Slot(int, str)
    def voidLine(self, row: int, qty: str) -> None:
        if not self.order or self._is_printing():
            return
        self.b.cart.set_qty(row, Decimal(qty))
        if self.save():
            self._print(self.order, kitchen_changes(self.b.cart, voids_only=True))

    @Slot()
    def cancelOrder(self) -> None:
        order = self.order
        if not order or self._is_printing():
            return
        if order.id:
            sent = [
                Change(x.id, x.name, -x.sent_qty, Decimal(0))
                for x in [*self.b.cart.lines, *self.b.cart.voided] if x.sent_qty
            ]
            title = self._title(order)
            self.store.cancel(order.id)
            if sent:
                self._print(order, sent, title, cancelled=True)
        self.leave()

    # Kitchen

    def _is_printing(self) -> bool:
        busy = bool(self.order and self.order.id in self.printing)
        if busy:
            self.b.message.emit("info", "The kitchen ticket is still printing. Try again in a moment.")
        return busy

    @Slot()
    def send(self) -> None:
        if not self.order or self._is_printing():
            return
        try:
            check_ready(self.order, self.b.cart)
        except OrderError as e:
            self.b.message.emit("bad", str(e))
            return
        if not self.save():
            return
        changes = kitchen_changes(self.b.cart)
        if changes:
            self._print(self.order, changes)
        self.leave()

    def print_paid(self, order: Order, changes: list[Change]) -> None:
        """Tell the kitchen about items that were paid for before being sent."""
        if self.b.settings.kitchen_kind or self.b.kitchen.on:
            self._print(order, changes, paid=True)
        else:
            self.store.mark_sent(order.id, changes)

    def _print(self, order: Order, changes: list[Change], title: str = "", cancelled: bool = False, paid: bool = False) -> None:
        s = self.b.settings
        order_id, title = order.id, title or self._title(order)
        heading = title if order.order_type == DINE_IN or title.startswith("To Go") else f"To Go: {title}"
        told = self.b.kitchen.request(
            order, changes, self._name("dining_tables", order.table_id), self._name("servers", order.server_id)
        )
        if not s.kitchen_kind:
            self._printed((order_id, title, changes, cancelled, paid, s.id, told, None))
            if told:
                return
            self.b.message.emit("info", f"{title} saved. No kitchen printer is set up, so nothing was printed.")
            return
        kind, target, register_id = s.kitchen_kind, s.kitchen_target, s.id
        ticket = kitchen_ticket(
            heading, self._name("servers", order.server_id), [(c.name, c.qty) for c in changes],
            datetime.now(), s.kitchen_width,
        )

        def work(_):
            error = None
            try:
                send(kind, target, ticket)
            except PrinterError as e:
                error = str(e)
            except Exception as e:  # must always report back, or the order stays locked
                error = f"{type(e).__name__}: {e}"
            return order_id, title, changes, cancelled, paid, register_id, told, error

        self.printing.add(order_id)
        self.b.start_job(self.printers, work, self._printed)

    @Slot(object)
    def _printed(self, result) -> None:
        order_id, title, changes, cancelled, paid, register_id, told, error = result
        self.printing.discard(order_id)
        if cancelled:  # it can't be sent again, so the display is told even if the paper failed
            self.store.queue(register_id, told)
        if error and cancelled:
            self.b.message.emit("bad", f"{title} is cancelled, but the kitchen wasn't told. {error}")
        elif error and paid:
            self.b.message.emit("bad", f"{title} is paid, but the kitchen ticket didn't print. Print it from Orders. {error}")
        elif error:
            self.b.message.emit("bad", f"{title} is saved, but the kitchen ticket didn't print. {error}")
        elif not cancelled:
            self.store.mark_sent(order_id, changes, register_id, told)
            if self.order and self.order.id == order_id:
                self._reload()
        if paid:
            self.b.sales.reload()
        self.changed.emit()
        if told:
            self.b.kitchen.changed.emit()
            self.b.kitchen.send_waiting()

    def _reload(self) -> None:
        try:
            order, lines = self.store.load(self.order.id)
        except OrderError:  # every line was voided, which closes the order
            self.leave()
            return
        self.order = order
        self.b.cart.lines = [x for x in lines if x.qty]
        self.b.cart.voided = [x for x in lines if not x.qty]
        self._show()

    @Slot()
    def testKitchen(self) -> None:
        s = self.b.settings
        ticket = kitchen_ticket("Test", s.cashier, [("Kitchen printer works", Decimal(1))], datetime.now(), s.kitchen_width)

        def work(_):
            try:
                send(s.kitchen_kind, s.kitchen_target, ticket)
            except PrinterError as e:
                return str(e)

        self.b.start_job(self.printers, work, self._tested)

    @Slot(object)
    def _tested(self, error) -> None:
        self.b.message.emit("bad" if error else "good", error or "Sent to the kitchen printer. Check that it printed.")
