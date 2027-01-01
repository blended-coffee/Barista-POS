"""Everything the QML screens can see or do."""

import sqlite3
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import (
    Property, QAbstractListModel, QEvent, QModelIndex, QObject, QRunnable, Qt, QThreadPool, QUrl, Signal, Slot,
)
from PySide6.QtGui import QGuiApplication

from .. import __version__
from ..change_log import changes
from ..config import Settings, check_register
from ..core.cart import Cart, CartError
from ..core.records import RecordError, Records
from ..core.totals import dec, rnd
from ..db import Database
from ..erpnext.client import ERPNextClient, ERPNextError, site_address
from ..erpnext.pull import (
    check_access, download_images, image_path, list_profiles, pull_catalog, rules_from_profile,
)
from ..hardware.find_printers import find_printers
from ..hardware.scanner import KeyBurst, SerialScanner
from ..hardware.terminal import DRIVERS
from ..hardware.tickets import OFFICE
from .data import DataEditor
from .floor import Floor
from .kitchen import KitchenLink
from .loyalty import Loyalty
from .pay import Pay
from .sales import SalesDesk

PAGE = 60
SCHEMES = {"system": Qt.ColorScheme.Unknown, "light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}
# Settings the Setup screen may change directly.
OPTIONS = ("receipt_auto", "receipt_footer", "drawer", "terminal", "scanner_port", "submit_sales", "customer_screen", "promo", "kitchen_display", "loyalty")


def _local_date(utc: str) -> str:
    return datetime.fromisoformat(utc).astimezone().date().isoformat() if utc else ""


def _paper(kind: str, width: int) -> int:
    """Only an installed printer has a driver to print office pages with."""
    return 42 if width == OFFICE and kind in ("network", "device") else width


class ListModel(QAbstractListModel):
    """List of dicts, one role per key."""

    keys: tuple[str, ...] = ()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[dict] = []

    def roleNames(self):
        return {Qt.UserRole + i: k.encode() for i, k in enumerate(self.keys)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if index.isValid() and role >= Qt.UserRole:
            return self.rows[index.row()].get(self.keys[role - Qt.UserRole])


class ItemsModel(ListModel):
    keys = ("itemCode", "name", "price", "image")

    def __init__(self, backend):
        super().__init__(backend)
        self._backend = backend
        self._text = self._group = ""
        self._more = False

    def search(self, text: str, group: str) -> None:
        self._text, self._group = text, group
        self.beginResetModel()
        self.rows = self._load(0)
        self.endResetModel()

    def _load(self, offset: int) -> list[dict]:
        found = self._backend.db.find_items(self._text, self._group, PAGE, offset)
        self._more = len(found) == PAGE
        return [self._backend.tile(i) for i in found]

    def canFetchMore(self, parent):
        return not parent.isValid() and self._more

    def fetchMore(self, parent):
        rows = self._load(len(self.rows))
        if rows:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(rows) - 1)
            self.rows += rows
            self.endInsertRows()


class CartModel(ListModel):
    keys = ("name", "detail", "qty", "amount", "status")

    def sync(self, rows: list[dict]) -> None:
        """Update in place where possible, so the list doesn't jump while the cashier works."""
        if len(rows) == len(self.rows) + 1 and rows[:-1] == self.rows:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows))
            self.rows = rows
            self.endInsertRows()
        elif len(rows) == len(self.rows):
            self.rows = rows
            if rows:
                self.dataChanged.emit(self.index(0), self.index(len(rows) - 1))
        else:
            self.beginResetModel()
            self.rows = rows
            self.endResetModel()


class _Signals(QObject):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)
    finished = Signal()


class _Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.work, self.signals, self.finished = work, _Signals(), False

    def run(self):
        try:
            result = self.work(self.signals.progress.emit)
        except ERPNextError as e:
            self.signals.failed.emit(str(e))
        except Exception as e:  # shown rather than lost in a worker thread
            self.signals.failed.emit(f"Unexpected problem: {type(e).__name__}: {e}")
        else:
            self.signals.done.emit(result)
        self.finished = True
        self.signals.finished.emit()


class Backend(QObject):
    cartChanged = Signal()
    catalogChanged = Signal()
    settingsChanged = Signal()
    darkChanged = Signal()
    promosChanged = Signal()  # apart from settingsChanged, so other settings don't reload the pictures
    printersChanged = Signal()
    busyChanged = Signal()
    profilesChanged = Signal()
    message = Signal(str, str)  # kind (info, good, bad), text
    itemAdded = Signal(int)
    scanned = Signal(str)

    def __init__(self, folder: Path, demo: bool = False):
        super().__init__()
        self.folder, self.demo = folder, demo
        self.images = folder / "images"
        self.db = Database(folder / "pos.db")
        Settings.import_file(self.db.conn, folder)
        self.settings = Settings()  # until a register is chosen
        if not Settings.registers(self.db.conn):
            self.newsSeen()  # a new installation has no update to read about
        self._appearance = self.db.meta("appearance") or (
            "dark" if any(r.dark for r in Settings.registers(self.db.conn)) else "system"
        )
        self._hints = QGuiApplication.styleHints()
        self._hints.colorSchemeChanged.connect(self._scheme_changed)
        self._hints.setColorScheme(SCHEMES[self._appearance])
        self._signed_in = False
        self.records = Records(self.db.conn)
        self.cart = Cart()
        self._profile: dict = {}
        self._busy, self._profiles = "", []
        self._on_success = self._on_failure = None
        self._printers: list[dict] = []
        self._finding = False
        self._jobs = set()  # keeps running jobs alive
        self._scan_on = True
        self._burst = KeyBurst()
        self._items = ItemsModel(self)
        self._cart_model = CartModel(self)
        self._data = DataEditor(self)
        self._kitchen = KitchenLink(self)
        self._floor = Floor(self)
        self._sales = SalesDesk(self)
        self._loyalty = Loyalty(self)
        self._pay = Pay(self)
        self._scanner = SerialScanner(self)
        self._scanner.code.connect(self._scan)
        self._scanner.lost.connect(lambda text: self.message.emit("bad", text))
        self.reload_catalog()

    @Property(QObject, constant=True)
    def data(self):
        return self._data

    @Property(QObject, constant=True)
    def floor(self):
        return self._floor

    @Property(QObject, constant=True)
    def kitchen(self):
        return self._kitchen

    @Property(QObject, constant=True)
    def loyalty(self):
        return self._loyalty

    @Property(QObject, constant=True)
    def pay(self):
        return self._pay

    @Property(QObject, constant=True)
    def sales(self):
        return self._sales

    @property
    def profile(self) -> dict:
        """The downloaded POS Profile, or the register's own settings in the same shape."""
        return self._profile

    # Catalog

    def reload_catalog(self) -> None:
        self._profile = (self.settings.use_erpnext and self.db.profile()) or self.settings.shop_profile()
        self.cart.rules = rules_from_profile(self._profile)
        self._items.search("", "")
        self.catalogChanged.emit()
        self.refresh_cart()

    def payment_modes(self) -> list[dict]:
        return self.db.payment_modes(from_profile="downloaded_at" in self._profile)

    def money(self, value: Decimal, symbol: bool = False) -> str:
        return (self._profile.get("symbol", "") if symbol else "") + f"{value:,.2f}"

    def tile(self, item: dict) -> dict:
        path = image_path(self.images, item["image"]) if item["image"] else None
        return {
            "itemCode": item["item_code"],
            "name": item["name"],
            "price": self.money(item["rate"]) if item["rate"] is not None else "No price",
            "image": QUrl.fromLocalFile(str(path)).toString() if path and path.exists() else "",
        }

    @Property(QObject, constant=True)
    def items(self):
        return self._items

    @Property("QStringList", notify=catalogChanged)
    def groups(self):
        return self.db.groups()

    @Property(bool, notify=catalogChanged)
    def hasCatalog(self):
        return self.db.count_items() > 0

    @Property(str, notify=catalogChanged)
    def customer(self):
        return self._profile.get("customer") or "Walk-in customer"

    @Property(str, notify=catalogChanged)
    def catalogInfo(self):
        if "downloaded_at" not in self._profile:
            return f"{self.db.count_items():,} items"
        when = self._profile["downloaded_at"].replace("T", " ")[:16]
        return f"{self.db.count_items():,} items, updated {when}"

    @Slot(str, str)
    def search(self, text: str, group: str) -> None:
        self._items.search(text.strip(), group)

    # Change log

    @Slot(result="QVariantList")
    def changeLog(self):
        return changes()

    @Slot(result="QVariantList")
    def news(self):
        """What changed since someone last read about it here. 0.1.0 didn't keep track yet."""
        return changes(after=self.db.meta("seen_version") or "0.1.0")

    @Slot()
    def newsSeen(self) -> None:
        self.db.set_meta("seen_version", __version__)

    # Cart

    @Property(QObject, constant=True)
    def cartLines(self):
        return self._cart_model

    @Property("QVariantMap", notify=cartChanged)
    def totals(self):
        t = self.cart.totals()
        qty = sum((line.qty for line in self.cart.lines), Decimal(0))
        return {
            "net": self.money(t.net_total),
            "taxes": [
                {"label": r.description + (", included" if r.inclusive else ""), "amount": self.money(r.amount)}
                for r in t.taxes
            ],
            "payable": self.money(t.payable, symbol=True),
            "count": f"{qty.normalize():f}",
            "empty": not self.cart.lines,
        }

    def refresh_cart(self) -> None:
        if not self.cart.lines:
            self._loyalty.kept = None  # the next customer must not get this one's card
        self._cart_model.sync(
            [
                {
                    "name": line.name,
                    "detail": f"{self.money(line.rate)} per {line.uom}",
                    "qty": f"{line.qty.normalize():f}",
                    "amount": self.money(rnd(line.rate * line.qty)),
                    "status": self._line_status(line),
                }
                for line in self.cart.lines
            ]
        )
        self.cartChanged.emit()

    def _line_status(self, line) -> str:
        if not self.hospitality:
            return ""
        left = line.qty - line.sent_qty
        if not left:
            return "Sent"
        if left < 0:
            return "Void not sent"
        return f"{left.normalize():f} new" if line.sent_qty else "New"

    def records_changed(self) -> None:
        """Hand-kept data was edited: refresh everything that shows it."""
        if self.settings.cashier not in self.cashiers:
            self.settings.cashier = ""
            self._signed_in = False
            self.save_settings()
        self._items.search("", "")
        self.catalogChanged.emit()
        self.settingsChanged.emit()
        self._floor.changed.emit()
        self._floor.orderChanged.emit()
        self._pay.changed.emit()  # payment modes

    def _add(self, item: dict) -> None:
        if self.hospitality and not self._floor.order:
            self.message.emit("bad", "Open a table or a To Go order first.")
            return
        try:
            row = self.cart.add(item)
        except CartError as e:
            self.message.emit("bad", str(e))
        else:
            self._floor.save() if self.hospitality else self.refresh_cart()
            self.itemAdded.emit(row)

    @Slot(str)
    def addItem(self, item_code: str) -> None:
        item = self.db.item(item_code)
        if item:
            self._add(item)

    @Slot(str, result=bool)
    def addCode(self, code: str) -> bool:
        """Add by barcode or item code, whether scanned or typed."""
        item = self.db.item_by_barcode(code.strip())
        if not item:
            hint = " Scan loyalty cards after pressing Pay." if self.settings.loyalty else ""
            self.message.emit("bad", f"No item has the code {code.strip()}.{hint}")
            return False
        self._add(item)
        return True

    @Slot(int, int)
    def stepQty(self, row: int, step: int) -> None:
        self.setQty(row, str(max(self.cart.lines[row].qty + step, Decimal(0))))

    @Slot(int, str)
    def setQty(self, row: int, text: str) -> None:
        if self.hospitality:
            self._floor.set_qty(row, text)
            return
        try:
            self.cart.set_qty(row, text)
        except CartError as e:
            self.message.emit("bad", str(e))
        self.refresh_cart()

    @Slot()
    def clearCart(self) -> None:
        self.cart.clear()
        self.refresh_cart()

    # Scanner

    @Slot(bool)
    def setScanning(self, on: bool) -> None:
        self._scan_on = on

    def eventFilter(self, obj, event):
        # The application delivers a key to several objects; handle it once, at the window.
        if event.type() == QEvent.KeyPress and obj.isWindowType():
            now = time.monotonic()
            if event.key() not in (Qt.Key_Return, Qt.Key_Enter):
                self._burst.feed(event.text(), now)
            elif code := self._burst.enter(now):
                if self._scan_on:
                    self._scan(code)
                    return True
                if self._pay.active:
                    # A barcode must never be taken as an amount of money.
                    self._pay.scan(code)
                    return True
        return False

    @Slot(str)
    def _scan(self, code: str) -> None:
        if self._scan_on:
            self.scanned.emit(code)
            self.addCode(code)
        elif self._pay.active:
            self._pay.scan(code)

    @Property("QStringList", notify=settingsChanged)
    def scannerPorts(self):
        now = self.settings.scanner_port
        found = SerialScanner.ports()
        return found if not now or now in found else [now, *found]

    # Settings

    @Property("QVariantMap", notify=settingsChanged)
    def setup(self):
        s = self.settings
        return {
            "useERPNext": s.use_erpnext, "siteUrl": s.site_url, "apiKey": s.api_key, "posProfile": s.pos_profile,
            "registered": s.registered, "signedIn": self._signed_in, "registerName": s.register_name, "createdAt": _local_date(s.created_at),
            "register": s.register, "cashier": s.cashier, "industry": s.industry,
            "shopName": s.shop_name, "shopSymbol": s.shop_symbol,
            "taxes": [
                {"label": t["description"] or t["account_head"], "inclusive": t["inclusive"]}
                for t in self._profile["taxes"]
            ],
            "kitchenKind": s.kitchen_kind, "kitchenTarget": s.kitchen_target, "kitchenWidth": s.kitchen_width,
            "kitchenDisplay": s.kitchen_display,
            "receiptKind": s.receipt_kind, "receiptTarget": s.receipt_target, "receiptWidth": s.receipt_width,
            "receiptAuto": s.receipt_auto, "receiptFooter": s.receipt_footer, "drawer": s.drawer,
            "terminal": s.terminal, "scannerPort": s.scanner_port, "submitSales": s.submit_sales,
            "loyalty": s.loyalty, "customerScreen": s.customer_screen, "promo": s.promo, "demo": self.demo,
            "fromERPNext": "downloaded_at" in self._profile,
        }

    @Property(bool, notify=darkChanged)
    def dark(self):
        if self._appearance == "system":
            return self._hints.colorScheme() == Qt.ColorScheme.Dark
        return self._appearance == "dark"

    @Property(str, notify=darkChanged)
    def appearance(self):
        return self._appearance

    @Slot(str)
    def setAppearance(self, name: str) -> None:
        """light, dark or system. For the whole computer, so it holds before a register is chosen."""
        if name in SCHEMES:
            self._appearance = name
            self.db.set_meta("appearance", name)
            self._hints.setColorScheme(SCHEMES[name])  # title bar and file dialogs follow
            self.darkChanged.emit()

    @Slot()
    def _scheme_changed(self) -> None:
        self.darkChanged.emit()

    def save_settings(self) -> None:
        self.settings.save(self.db.conn)
        self.settingsChanged.emit()

    @Slot()
    def toggleDark(self) -> None:
        self.setAppearance("light" if self.dark else "dark")

    def setCashier(self, name: str) -> None:
        self.settings.cashier = name.strip()
        self._signed_in = True
        self.save_settings()
        self._pay.resume()

    @Slot(str, result=bool)
    def needsPin(self, name: str) -> bool:
        return self.records.has_pin(name)

    @Slot(str, str, result=str)
    def signIn(self, name: str, pin: str) -> str:
        """Returns what's wrong, or nothing if this cashier is now selling."""
        if not self.records.pin_matches(name, pin):
            return "That PIN isn't right."
        self.setCashier(name)
        return ""

    def cashier_id(self) -> int | None:
        row = self.db.conn.execute("SELECT id FROM cashiers WHERE name = ?", (self.settings.cashier,)).fetchone()
        return row["id"] if row else None

    @Property("QStringList", notify=settingsChanged)
    def cashiers(self):
        return [c["name"] for c in self.records.names("cashiers")]

    @Slot(str, result=str)
    def addCashier(self, name: str) -> str:
        """Add a cashier and switch to them. Returns what's wrong, if anything."""
        try:
            self.records.save("cashiers", None, {"name": name})
        except RecordError as e:
            return str(e)
        self.setCashier(name)
        self._data.reload()
        return ""

    @property
    def hospitality(self) -> bool:
        return self.settings.industry == "hospitality"

    def _sale_open(self) -> str:
        """Why prices, taxes or the industry can't change right now, if they can't."""
        store = self._floor.store
        for r in Settings.registers(self.db.conn):
            if store.unfinished_retail(r.id):
                return f"Finish the sale that was interrupted on {r.register_name} first."
        count = store.count_open()
        if count:
            return f"Close the {count} open order{'s' if count > 1 else ''} first."
        return "Finish or clear the current sale first." if self.cart.lines else ""

    @Slot(str)
    def setIndustry(self, industry: str) -> None:
        if industry == self.settings.industry:
            return
        if problem := self._sale_open():
            self.message.emit("bad", problem)
            return
        self._floor.leave()
        self.settings.industry = industry
        self.save_settings()
        if self.demo and self.hospitality and not self.records.rows("tables"):
            from ..demo import load_floor

            load_floor(self.db)
        self.records_changed()

    @Slot(str, str, result=str)
    def setShop(self, name: str, symbol: str) -> str:
        """Returns what's wrong, or nothing if saved."""
        if problem := self._sale_open():
            return problem
        self.settings.shop_name, self.settings.shop_symbol = name.strip(), symbol.strip()[:4]
        self.reload_catalog()
        self.save_settings()
        self.message.emit("good", "Shop details saved.")
        return ""

    @Slot(str, str, bool, result=str)
    def addTax(self, name: str, rate: str, inclusive: bool) -> str:
        """Returns what's wrong, or nothing if added."""
        name = name.strip()
        if not name:
            return "Enter the tax name."
        if any(t["name"].casefold() == name.casefold() for t in self.settings.shop_taxes):
            return f"{name} is already added. Remove it first to change it."
        try:
            value = dec(rate.strip().removesuffix("%"))
        except ArithmeticError:
            return "Enter the tax rate as a number."
        if not value.is_finite() or not 0 < value <= 100:
            return "Enter a tax rate above 0, up to 100."
        tax = {"name": name, "rate": f"{value.normalize():f}", "inclusive": inclusive}
        return self._set_taxes([*self.settings.shop_taxes, tax])

    @Slot(int, result=str)
    def removeTax(self, row: int) -> str:
        """Returns what's wrong, or nothing if removed."""
        return self._set_taxes([t for i, t in enumerate(self.settings.shop_taxes) if i != row])

    def _set_taxes(self, taxes: list[dict]) -> str:
        if problem := self._sale_open():
            return problem
        self.settings.shop_taxes = taxes
        self.reload_catalog()
        self.save_settings()
        return ""

    @Property("QVariantList", notify=printersChanged)
    def printers(self):
        return self._printers

    @Property(bool, notify=printersChanged)
    def findingPrinters(self):
        return self._finding

    @Slot()
    def findPrinters(self) -> None:
        if not self._finding:
            self._finding = True
            self.printersChanged.emit()
            self.start_job(QThreadPool.globalInstance(), lambda _: find_printers(), self._found, self._not_found)

    @Slot(object)
    def _found(self, printers: list[dict]) -> None:
        self._printers, self._finding = printers, False
        self.printersChanged.emit()

    @Slot(str)
    def _not_found(self, text: str) -> None:
        self._found([])
        self.message.emit("bad", f"Couldn't list the printers. {text}")

    @Slot(str, str, int)
    def setKitchen(self, kind: str, target: str, width: int) -> None:
        s = self.settings
        s.kitchen_kind, s.kitchen_target, s.kitchen_width = kind, target.strip(), _paper(kind, width)
        self.save_settings()

    @Slot(str, str, int)
    def setReceipt(self, kind: str, target: str, width: int) -> None:
        s = self.settings
        s.receipt_kind, s.receipt_target, s.receipt_width = kind, target.strip(), _paper(kind, width)
        self.save_settings()

    @Slot(str, "QVariant")
    def setOption(self, name: str, value) -> None:
        if name not in OPTIONS or (name == "terminal" and value and not (self.demo and value in DRIVERS)):
            return
        setattr(self.settings, name, type(getattr(self.settings, name))(value))
        self.save_settings()
        if name == "scanner_port":
            self._scanner.open(self.settings.scanner_port)

    @Property("QVariantList", notify=promosChanged)
    def promos(self):
        """Pictures for the customer screen, in the order they are shown."""
        paths = [(image, image_path(self.images, image)) for image in self.settings.promo_images]
        return [{"id": i, "url": QUrl.fromLocalFile(str(p)).toString()} for i, p in paths if p.exists()]

    @Slot(QUrl)
    def addPromo(self, url: QUrl) -> None:
        if image := self._data.addPicture(url):
            self.settings.promo_images = [*self.settings.promo_images, image]
            self.save_settings()
            self.promosChanged.emit()

    @Slot(str)
    def removePromo(self, image: str) -> None:
        if image not in self.settings.promo_images:
            return
        self.settings.promo_images = [i for i in self.settings.promo_images if i != image]
        self.save_settings()
        self.promosChanged.emit()
        try:
            image_path(self.images, image).unlink(missing_ok=True)
        except OSError:
            pass  # still open somewhere; it is only a leftover copy

    @Property("QVariantList", notify=settingsChanged)
    def registers(self):
        return [
            {
                "id": r.id, "name": r.register_name, "code": r.register,
                "note": "Hospitality" if r.industry == "hospitality" else "Retail",
            }
            for r in Settings.registers(self.db.conn)
        ]

    def _use(self, settings: Settings) -> None:
        """Work as this register. The cashier is chosen next, every time."""
        self.settings, self._signed_in, self._profiles = settings, False, []
        self._scanner.open(settings.scanner_port)
        # Before cashiers were records, the name was only a setting.
        if settings.cashier and not self.records.rows("cashiers"):
            self.records.save("cashiers", None, {"name": settings.cashier})
        self.reload_catalog()
        self.settingsChanged.emit()
        self.promosChanged.emit()
        self._kitchen.changed.emit()
        self.profilesChanged.emit()

    @Slot(int)
    def selectRegister(self, register_id: int) -> None:
        for settings in Settings.registers(self.db.conn):
            if settings.id == register_id:
                self._use(settings)

    @Slot()
    def leaveRegister(self) -> None:
        """Back to the choice of register. Open table orders stay saved."""
        if self._busy:
            self.message.emit("bad", "Wait for ERPNext to finish first.")
        elif self.cart.lines and not self.hospitality:
            self.message.emit("bad", "Finish or clear the current sale first.")
        else:
            self._floor.leave()
            self._use(Settings())

    @Slot(str, str, str, str, str, result=str)
    def createRegister(self, name: str, code: str, industry: str, shop: str, symbol: str) -> str:
        """Make a register and start using it. Returns what's wrong, or nothing if created."""
        if industry not in ("retail", "hospitality"):
            return "Choose Retail or Hospitality."
        others = Settings.registers(self.db.conn)
        s = Settings(use_erpnext=any(r.use_erpnext for r in others), industry=industry, shop_name=shop.strip(), shop_symbol=symbol.strip()[:4])
        try:
            s.register_name, s.register = check_register(name, code)
            s.create(self.db.conn)
        except ValueError as e:
            return str(e)
        except sqlite3.Error as e:
            return f"The register couldn't be saved on this computer: {e}"
        self._use(s)
        return ""

    @Slot(str, str, result=str)
    def setRegister(self, name: str, code: str) -> str:
        """Returns what's wrong, or nothing if saved."""
        s = self.settings
        old = s.register_name, s.register
        try:
            s.register_name, s.register = check_register(name, code)
            self.save_settings()
        except ValueError as e:
            s.register_name, s.register = old
            return str(e)
        self.message.emit("good", "Register saved.")
        return ""

    @Slot(str)
    def setProfile(self, name: str) -> None:
        self.settings.pos_profile = name
        self.save_settings()

    # ERPNext

    @Slot(bool)
    def useERPNext(self, on: bool) -> None:
        """Sell with the POS Profile, or with the shop's own payment modes, taxes and currency."""
        s = self.settings
        if problem := "Wait until ERPNext has finished." if self._busy else self._sale_open():
            self.message.emit("bad", problem)
            self.settingsChanged.emit()  # puts the switch back
            return
        if not on and not s.shop_symbol:
            s.shop_symbol = self._profile.get("symbol", "")[:4]
        s.use_erpnext = on
        self.reload_catalog()
        self.save_settings()
        self._data.reload()
        self._sales.reload()
        self._pay.changed.emit()
        self._kitchen.changed.emit()

    @Property(str, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property("QStringList", notify=profilesChanged)
    def profiles(self):
        return self._profiles or [p for p in [self.settings.pos_profile] if p]

    @Slot(str)
    def _set_busy(self, text: str) -> None:
        self._busy = text
        self.busyChanged.emit()

    def start_job(self, pool, work, done, failed=None, progress=None) -> None:
        """Run work on another thread. The callbacks must be methods of QObjects, so Qt
        delivers them on the UI thread."""
        job = _Job(work)
        job.setAutoDelete(False)
        self._jobs.add(job)
        job.signals.done.connect(done)
        if failed:
            job.signals.failed.connect(failed)
        if progress:
            job.signals.progress.connect(progress)
        # Queued after the callbacks above.
        job.signals.finished.connect(self._forget_jobs)
        pool.start(job)

    @Slot()
    def _forget_jobs(self) -> None:
        self._jobs = {j for j in self._jobs if not j.finished}

    @Slot(object)
    def _job_done(self, result) -> None:
        self._set_busy("")
        self._on_success(result)

    @Slot(str)
    def _job_failed(self, text: str) -> None:
        self._set_busy("")
        self.message.emit("bad", text)
        if self._on_failure:
            self._on_failure()

    def _start(self, text: str, work, done, failed=None) -> None:
        if self._busy:
            return
        self._set_busy(text)
        self._on_success, self._on_failure = done, failed
        self.start_job(QThreadPool.globalInstance(), work, self._job_done, self._job_failed, self._set_busy)

    @Slot(str, str, str)
    def connectSite(self, url: str, key: str, secret: str) -> None:
        s = self.settings
        s.site_url, s.api_key = site_address(url), key.strip()
        try:
            if secret:
                s.set_secret(secret.strip())
            secret = secret.strip() or s.get_secret()
        except Exception as e:
            self.message.emit("bad", f"Couldn't use this computer's password store: {e}")
            return
        self.save_settings()

        def work(_):
            with ERPNextClient(s.site_url, s.api_key, secret) as client:
                problems = check_access(client)
                if problems:
                    raise ERPNextError("\n".join(problems))
                return list_profiles(client)

        def done(names):
            self._profiles = names
            if names and s.pos_profile not in names:
                self.setProfile(names[0])
            self.profilesChanged.emit()
            if names:
                self.message.emit("good", "Connected. Choose a POS Profile, then press Sync ERPNext.")
            else:
                self.message.emit("bad", "Connected, but this user can't see any enabled POS Profile.")

        self._start("Connecting", work, done)

    @Slot()
    def getItems(self) -> None:
        s = self.settings
        if self.demo:
            self.message.emit("info", "Demo mode uses sample items and never contacts ERPNext.")
            return
        if problem := self._sale_open():
            self.message.emit("bad", problem)
            return
        if not (s.use_erpnext and s.pos_profile):
            self.message.emit("bad", "Connect to ERPNext and choose a POS Profile in Setup first.")
            return
        try:
            secret = s.get_secret()
        except Exception as e:
            self.message.emit("bad", f"Couldn't use this computer's password store: {e}")
            return

        def work(progress):
            with ERPNextClient(s.site_url, s.api_key, secret) as client:
                catalog = pull_catalog(client, s.pos_profile, progress)
                progress("Saving items")
                db = Database(self.folder / "pos.db")
                try:
                    db.replace_catalog(catalog)
                finally:
                    db.close()
                return len(catalog["items"]), download_images(client, catalog["items"], self.images, progress)

        def done(result):
            count, failed = result
            self.clearCart()
            self.reload_catalog()
            self._data.reload()
            self._pay.changed.emit()  # payment modes
            self.settingsChanged.emit()
            note = f" {failed} pictures couldn't be downloaded." if failed else ""
            self.message.emit("good", f"{count:,} items ready to sell.{note}")

        self._start("Connecting", work, done)
