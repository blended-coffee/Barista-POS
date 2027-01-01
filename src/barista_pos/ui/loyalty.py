"""Loyalty cards on the payment being taken."""

from decimal import Decimal, InvalidOperation

from PySide6.QtCore import Property, QObject, QThreadPool, Signal, Slot

from ..core.loyalty import LoyaltyStore, usable, worth
from ..core.records import RecordError
from ..erpnext.client import ERPNextClient, ERPNextError, Unanswered, Unreachable
from ..erpnext.kitchen import loyalty_card


class Loyalty(QObject):
    rulesChanged = Signal()
    scanned = Signal()
    unknown = Signal(str)  # a number that isn't one of the shop's own cards yet

    def __init__(self, backend):
        super().__init__(backend)
        self.b = backend
        self.store = LoyaltyStore(backend.db.conn)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.kept: dict | None = None  # the card of a retail sale whose payment was left, for when it is paid after all
        self._asking: tuple[str, str] | None = None  # the order and card ERPNext is being asked about

    @property
    def on(self) -> bool:
        return self.b.settings.loyalty

    @property
    def _pay(self):
        return self.b.pay

    def card(self) -> dict | None:
        return self.store.card(self._pay.order.id) if self._pay.order else None

    def usable(self, due: Decimal) -> int:
        card = self.card()
        return usable(self.store.available(card), Decimal(card["value"]), due) if card else 0

    def state(self, due: Decimal) -> dict:
        """For the payment screen."""
        card = self.card()
        out = {"shown": self.on or bool(card), "asking": self._asking is not None, "has": bool(card)}
        if not card:
            return out
        points, can_use = self.store.available(card), self.usable(due)
        known = card["source"] == "local" or card["online"]
        value = Decimal(card["value"])
        return {
            **out, "title": card["holder"] or card["card"], "points": f"{points:,} points" if known else "Points unknown offline",
            "note": card.get("note", ""), "canUse": can_use,
            "rate": f"{can_use:,} points are worth {self.b.money(worth(can_use, value))} here.",
        }

    # Adding and removing a card. These return what's wrong, or nothing.

    def _blocked(self) -> str:
        used = self._pay.order and any(p["points"] for p in self._pay._rows())
        return "Remove the payment with points first." if used else ""

    @Slot(str, result=str)
    def accept(self, text: str) -> str:
        number = text.strip()
        if not self.on or not self._pay._ready():
            return ""
        if not number or len(number) > 140:
            return "Scan the card, or type its number."
        if problem := self._blocked():
            return problem
        if self.b.settings.use_erpnext:
            return self._ask(number)
        card = self.store.find(number)
        if not card:
            self.unknown.emit(number)
        elif not card["active"]:
            return f"Loyalty card {number} is deactivated in Data."
        else:
            self._attach(card)
        return ""

    @Slot(str, result=str)
    def register(self, number: str) -> str:
        """Add a new card of the shop's own and use it."""
        try:
            self.b.records.save("cards", None, {"name": number})
        except RecordError as e:
            return str(e)
        self.b.data.reload()
        return self.accept(number)

    @Slot(result=str)
    def remove(self) -> str:
        if not self._pay._ready():
            return ""
        if problem := self._blocked():
            return problem
        self._attach(None)
        return ""

    def _attach(self, card: dict | None) -> None:
        self.store.attach(self._pay.order.id, card)
        self._pay.changed.emit()

    def opened(self) -> None:
        """A payment was opened, perhaps one that had a card before."""
        kept, self.kept = self.kept, None
        if kept and not self.card():
            self.store.attach(self._pay.order.id, kept)
        card = self.card()
        if card and card["source"] == "erpnext":
            self._ask(card["card"], again=True)  # its points may have changed since

    # ERPNext

    def _ask(self, number: str, again: bool = False) -> str:
        b, s = self.b, self.b.settings
        if b.demo:
            return "The demo never contacts ERPNext."
        if "downloaded_at" not in b.profile or not s.site_url:
            return "Connect to ERPNext in Setup and press Sync ERPNext first."
        if self._asking:
            return "" if again else "ERPNext is still being asked about a card. Wait a moment."
        site, key, get_secret, profile, uuid = s.site_url, s.api_key, s.get_secret, b.profile["name"], self._pay.order.uuid

        def work(_):
            try:
                with ERPNextClient(site, key, get_secret()) as client:
                    return uuid, number, again, loyalty_card(client, profile, number), "", False
            except ERPNextError as e:
                return uuid, number, again, None, str(e), isinstance(e, (Unanswered, Unreachable))

        self._asking = uuid, number
        b.start_job(self.pool, work, self._answered, self._failed)
        self._pay.changed.emit()
        return ""

    @Slot(object)
    def _answered(self, result) -> None:
        uuid, number, again, card, problem, offline = result
        self._asking = None
        say = self.b.message.emit
        if card:
            self.store.remember(card)
        elif not offline:
            self.store.forget(number)
        order, now = self._pay.order, self.card()
        if not order or order.uuid != uuid:
            if not again:
                say("bad", f"The payment was closed before ERPNext answered, so loyalty card {number} wasn't added.")
            self._pay.changed.emit()
            return
        if again and (not now or now["card"] != number):  # removed in the meantime
            self._pay.changed.emit()
            return
        if card:
            self._attach(card)
        elif offline and (known := self.store.remembered(number)):
            # Keep what the points are worth if some were used already.
            self._attach({**now, "online": False} if again else known)
            if not again:
                say("info", "ERPNext can't be reached. This sale still earns points, but none can be used now.")
        else:
            if again and not self._blocked():
                self._attach(None)
            say("bad", f"ERPNext can't be reached, and card {number} is new on this computer, so it can't be added now." if offline else problem)
            self._pay.changed.emit()

    @Slot(str)
    def _failed(self, text: str) -> None:
        self._asking = None
        self.b.message.emit("bad", f"The loyalty card couldn't be looked up. {text}")
        self._pay.changed.emit()

    # What the shop's own points cost and are worth

    @Property("QVariantMap", notify=rulesChanged)
    def rules(self):
        return self.store.rules()

    @Slot(str, str, result=str)
    def setRules(self, spend: str, value: str) -> str:
        """Returns what's wrong, or nothing if saved."""
        rules = {}
        for key, text, what in (("spend", spend, "how much to spend for a point"), ("value", value, "what a point is worth")):
            try:
                number = Decimal(text.replace(",", "").strip())
            except InvalidOperation:
                return f"Enter {what} as a number."
            if not number.is_finite() or not Decimal("0.01") <= number < 10**6:
                return f"Enter {what}, 0.01 or more."
            rules[key] = f"{number.normalize():f}"
        if Decimal(rules["value"]) > Decimal(rules["spend"]):
            return "A point can't be worth more than what it costs to earn."
        self.b.db.set_meta("loyalty_rules", rules)
        self.rulesChanged.emit()
        self.b.message.emit("good", "Loyalty points saved.")
        return ""
