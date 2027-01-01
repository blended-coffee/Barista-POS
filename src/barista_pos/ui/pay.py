"""Taking payment for the current sale or order, one or several ways."""

import copy
import sqlite3
from decimal import Decimal, InvalidOperation

from PySide6.QtCore import Property, QObject, QThreadPool, Signal, Slot

from ..core.cart import Cart
from ..core.loyalty import MODE, POINTS, for_sale, worth
from ..core.orders import RETAIL, Order, OrderError, check_ready, kitchen_changes
from ..core.sales import SalesStore, build_sale, quick_cash
from ..core.totals import ZERO, rnd
from ..hardware.terminal import DRIVERS, Result


class Pay(QObject):
    changed = Signal()
    opened = Signal()
    closed = Signal()

    def __init__(self, backend):
        super().__init__(backend)
        self.b = backend
        self.orders = backend.floor.store
        self.sales = SalesStore(backend.db.conn)
        self.order: Order | None = None
        self.cart: Cart | None = None
        self.done: dict | None = None  # the finished sale, while its change is on screen
        self.charging: int | None = None  # the payment the terminal is working on
        self.terminals = QThreadPool(self)
        self.terminals.setMaxThreadCount(1)

    # What the screen shows

    def _rows(self) -> list[dict]:
        return self.sales.payments(self.order.id) if self.order else []

    def _total(self) -> Decimal:
        return rnd(self.cart.totals().payable)

    def _due(self) -> Decimal:
        """Still to pay. A payment being charged, or that never answered, counts as spoken for."""
        return self._total() - sum((Decimal(p["amount"]) for p in self._rows()), ZERO)

    @Property("QVariantMap", notify=changed)
    def state(self):
        money = self.b.money
        if self.done:
            return {
                "active": True, "done": True, "receipt": self.done["receipt_no"],
                "total": money(Decimal(self.done["total"]), True), "change": money(Decimal(self.done["change"]), True),
                "hasChange": bool(Decimal(self.done["change"])), "canPrint": bool(self.b.settings.receipt_kind),
                "unused": money(Decimal(self.done["unused"])) if Decimal(self.done["unused"]) else "",
                "loyaltyNote": self._loyalty_note(self.done["loyalty"]),
            }
        if not self.order:
            return {"active": False, "done": False}
        due = self._due()
        return {
            "active": True, "done": False, "title": self._title(), "total": money(self._total(), True),
            "due": money(due, True), "dueText": f"{due:.2f}", "over": due < 0, "settled": due == 0,
            "charging": self.charging is not None, "terminal": self.b.settings.terminal in DRIVERS,
            "quick": [{"text": f"{v:.2f}", "label": "Exact" if v == due else money(v)} for v in quick_cash(due)] if due > 0 else [],
            "payments": [
                {
                    "id": p["id"], "mode": p["mode"], "amount": money(Decimal(p["amount"])), "reference": p["reference"],
                    "status": "charging" if p["id"] == self.charging else "taken" if p["status"] == "taken" else "unknown",
                    "refund": p["type"] not in ("Cash", POINTS),  # money has to be given back elsewhere
                }
                for p in self._rows()
            ],
            "loyalty": self.b.loyalty.state(due),
        }

    @staticmethod
    def _loyalty_note(loyalty: dict | None) -> str:
        if not loyalty:
            return ""
        if loyalty["source"] == "erpnext":
            return "ERPNext adds the points once this sale is sent and submitted."
        return f"Earned {loyalty['earned']:,} points. The card now has {loyalty['balance']:,}."

    @property
    def active(self) -> bool:
        return bool(self.order or self.done)

    def scan(self, code: str) -> None:
        """Only a loyalty card is of use here."""
        loyalty = self.b.loyalty
        if not loyalty.on or not self._ready() or self.b.db.item_by_barcode(code):
            self.ignore_scan()
            return
        self.changed.emit()  # puts the suggested amount back
        loyalty.scanned.emit()
        if problem := loyalty.accept(code):
            self.b.message.emit("bad", problem)

    def ignore_scan(self) -> None:
        self.b.message.emit("info", "Finish this payment before scanning.")
        self.changed.emit()  # puts the suggested amount back

    @Property("QVariantList", notify=changed)
    def modes(self):
        modes = [{"mode": m["mode"], "type": m["type"], "cash": m["type"] == "Cash", "bank": m["type"] == "Bank"} for m in self.b.payment_modes()]
        if self.order and self.b.loyalty.usable(self._due()):
            modes.append({"mode": MODE, "type": POINTS, "cash": False, "bank": False})
        return modes

    def _title(self) -> str:
        return self.b.customer if self.order.order_type == RETAIL else self.b.floor._title(self.order)

    # Opening and leaving

    @Slot()
    def start(self) -> None:
        b = self.b
        if self.order or self.done or not b.cart.lines:
            return
        if b.hospitality:
            floor = b.floor
            if not floor.order or floor._is_printing():
                return
            try:
                check_ready(floor.order, b.cart)
            except OrderError as e:
                b.message.emit("bad", str(e))
                return
            if not floor.save():
                return
            self._open(floor.order, b.cart)
            return
        # Stored before any money changes hands, so a crash can't lose a card payment.
        order = Order(RETAIL, cashier_id=b.cashier_id(), register_id=b.settings.id)
        cart = Cart(b.cart.rules)
        cart.lines = copy.deepcopy(b.cart.lines)
        try:
            self.orders.save(order, cart)
        except sqlite3.Error as e:
            b.message.emit("bad", f"This sale couldn't be saved: {e}")
            return
        self._open(order, cart)

    def _open(self, order: Order, cart: Cart) -> None:
        self.order, self.cart = order, cart
        self.b.loyalty.opened()
        self.changed.emit()
        self.opened.emit()

    def resume(self) -> None:
        """Go back to a payment that was interrupted, for example by a power cut."""
        b = self.b
        if self.order or self.done:
            return
        if b.hospitality:
            order = b.floor.order
            if order and order.id and self.sales.payments(order.id):
                self._open(order, b.cart)
            return
        order_id = self.orders.unfinished_retail(b.settings.id)
        if order_id is None:
            return
        order, lines = self.orders.load(order_id)
        cart = Cart(b.cart.rules)
        cart.lines = lines
        b.cart.lines = copy.deepcopy(lines)
        for line in b.cart.lines:
            line.id = None
        b.refresh_cart()
        if self.sales.payments(order_id):
            self._open(order, cart)
            b.message.emit("info", "This payment was interrupted. Finish it now.")
        else:
            self.orders.discard(order_id)
            b.message.emit("info", "The sale that was interrupted is back in the cart.")

    @Slot()
    def leave(self) -> None:
        """Back to the sale, or on to the next one if this is finished."""
        if self.done:
            self.done = None
        elif not self.order or self.charging is not None:
            return
        elif self._rows():
            self.b.message.emit("bad", "Remove the payments first.")
            return
        elif self.order.order_type == RETAIL:
            self.b.loyalty.kept = self.b.loyalty.card()
            self.orders.discard(self.order.id)
        self.order = self.cart = None
        self.changed.emit()
        self.closed.emit()

    # Taking payments. These return what's wrong, or nothing.

    def _amount(self, text: str) -> Decimal | str:
        try:
            value = Decimal(text.replace(",", "").strip())
        except InvalidOperation:
            return "Enter an amount."
        if not value.is_finite() or value <= 0 or value >= 10**9:
            return "Enter an amount above zero."
        if value != rnd(value):
            return "Use at most two decimals."
        return rnd(value)

    def _ready(self) -> bool:
        return bool(self.order) and self.charging is None

    @Slot(str, str, str, result=str)
    def take(self, mode: str, text: str, reference: str) -> str:
        """Cash, or a payment made elsewhere and confirmed by its reference."""
        kind = next((m["type"] for m in self.b.payment_modes() if m["mode"] == mode), None)
        if not self._ready() or kind is None:
            return ""
        amount = self._amount(text)
        if isinstance(amount, str):
            return amount
        due, reference = self._due(), reference.strip()[:60]
        if due <= 0:
            return "Nothing is left to pay."
        if kind != "Cash":
            if amount > due and kind != "Gift":
                return f"Only {self.b.money(due)} is left to pay."
            if not reference:
                return {
                    "Bank": "Enter the approval code.", "Gift": "Enter the certificate number.",
                }.get(kind, "Enter the reference number.")
            if kind == "Gift" and (used := self.sales.gift_used(reference)):
                return f"Certificate {reference} was already used on {used}."
        self.sales.add_payment(self.order.id, mode, kind, min(amount, due), amount, reference)
        self._finish_if_paid()
        return ""

    @Slot(str, result=str)
    def redeem(self, text: str) -> str:
        """Pay with points of the loyalty card."""
        card = self.b.loyalty.card()
        if not self._ready() or not card:
            return ""
        text = text.replace(",", "").strip()
        if not (text.isascii() and text.isdigit() and int(text)):
            return "Enter the points as a whole number."
        points, most = int(text), self.b.loyalty.usable(self._due())
        if points > most:
            return f"At most {most:,} points can be used on this sale."
        amount = worth(points, Decimal(card["value"]))
        if not amount:
            return "That is too few points to be worth anything."
        self.sales.add_payment(self.order.id, MODE, POINTS, amount, reference=str(points), points=points)
        self._finish_if_paid()
        return ""

    @Slot(str, str, result=str)
    def charge(self, mode: str, text: str) -> str:
        """Ask the payment terminal."""
        driver = DRIVERS.get(self.b.settings.terminal)
        if not self._ready() or not driver:
            return ""
        amount = self._amount(text)
        if isinstance(amount, str):
            return amount
        if amount > self._due():
            return f"Only {self.b.money(self._due())} is left to pay."
        # On record first: if the app stops now, it will ask about this payment when it starts again.
        payment_id = self.sales.add_payment(self.order.id, mode, "Bank", amount, status="pending")
        self.charging = payment_id
        self.changed.emit()
        reference = f"{self.order.uuid[:12]}-{payment_id}"

        def work(_):
            try:
                return payment_id, driver().charge(amount, reference)
            except Exception as e:  # the card may have been charged
                return payment_id, Result("unknown", message=f"The terminal connection failed: {e}")

        self.b.start_job(self.terminals, work, self._charged)
        return ""

    @Slot(object)
    def _charged(self, answer) -> None:
        payment_id, result = answer
        self.charging = None
        if result.status == "approved":
            self.sales.settle(payment_id, "taken", result.reference)
            self._finish_if_paid()
            return
        if result.status == "declined":
            self.sales.drop_payment(payment_id)
        else:
            self.sales.settle(payment_id, "unknown")
        self.b.message.emit("bad", result.message or "The terminal didn't confirm the payment.")
        self.changed.emit()

    @Slot(int, str, result=str)
    def confirm(self, payment_id: int, reference: str) -> str:
        """The cashier saw on the terminal that an unanswered payment was approved."""
        if not reference.strip():
            return "Enter the approval code shown on the terminal."
        if self._ready():
            self.sales.settle(payment_id, "taken", reference.strip()[:60])
            self._finish_if_paid()
        return ""

    @Slot(int)
    def remove(self, payment_id: int) -> None:
        if self._ready():
            self.sales.drop_payment(payment_id)
            self.changed.emit()

    # Finishing

    def _finish_if_paid(self) -> None:
        if self._due() == 0 and all(p["status"] == "taken" for p in self._rows()):
            self.finish()
        else:
            self.changed.emit()

    @Slot()
    def finish(self) -> None:
        """Turn the paid order into a sale. Also the way to close one that costs nothing."""
        if not self._ready():
            return
        b, s, order = self.b, self.b.settings, self.order
        names = {
            "register": s.register, "register_name": s.register_name, "cashier": s.cashier,
            "table": b.floor._name("dining_tables", order.table_id), "server": b.floor._name("servers", order.server_id),
            "number": self.orders.number(order.id),
        }
        kitchen = kitchen_changes(self.cart) if order.order_type != RETAIL else []
        try:
            card, rows = b.loyalty.card(), self._rows()
            loyalty = for_sale(card, rows, self._total(), b.payment_modes()[0]["mode"]) if card else None
            sale = build_sale(order, self.cart, rows, names, b.profile, loyalty)
            sale = self.sales.complete(order.id, s.id, sale)
        except (OrderError, sqlite3.Error) as e:
            b.message.emit("bad", f"The sale couldn't be finished, but its payments are kept. {e}")
            self.changed.emit()
            return
        self.done, self.order, self.cart = sale, None, None
        # The sale is safe from here on. Nothing below may undo it.
        if kitchen:
            b.floor.print_paid(order, kitchen)
        if order.order_type == RETAIL:
            b.clearCart()
        else:
            b.floor.leave()
        cash = any(p["type"] == "Cash" for p in sale["payments"])
        b.sales.print_sale(sale, drawer=cash and s.drawer, paper=s.receipt_auto)
        self.changed.emit()
        b.sales.reload()

    @Slot()
    def printReceipt(self) -> None:
        if self.done:
            self.b.sales.print_sale(self.done)
