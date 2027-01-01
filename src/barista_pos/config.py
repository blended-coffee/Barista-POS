"""Registers and their setup, kept in the local database.

The API secret is the exception: it lives in the OS keyring.
"""

import json
import os
import re
import sqlite3
import sys
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path

KEYRING_SERVICE = "barista-pos"


def data_dir() -> Path:
    if override := os.environ.get("BARISTA_POS_HOME"):
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"]) / "BaristaPOS"
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support/BaristaPOS"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "barista-pos"
    base.mkdir(parents=True, exist_ok=True)
    return base


def check_register(name: str, code: str) -> tuple[str, str]:
    """Cleaned name and code. Raises ValueError with a message for the user."""
    name, code = name.strip(), code.strip().upper()
    if not name:
        raise ValueError("Enter the register name.")
    if len(name) > 60:
        raise ValueError("The register name is too long.")
    if not re.fullmatch(r"[A-Z0-9-]{2,12}", code):
        raise ValueError("Use 2 to 12 letters, digits or dashes for the code, such as REG1.")
    return name, code


@dataclass
class Settings:
    use_erpnext: bool = False  # otherwise the shop's own payment modes, taxes and currency are used
    site_url: str = ""
    api_key: str = ""
    pos_profile: str = ""
    register: str = "REG1"  # code that starts every receipt number
    register_name: str = ""
    created_at: str = ""
    id: int | None = None  # set once the register is created
    cashier: str = ""
    dark: bool = False  # from before light or dark was chosen for the whole computer
    industry: str = "retail"  # or "hospitality"
    last_server: int = 0
    # Used until a POS Profile is downloaded, so the app works without ERPNext.
    shop_name: str = ""
    shop_symbol: str = ""
    shop_taxes: list[dict] = field(default_factory=list)  # name, rate, inclusive; none unless added
    kitchen_kind: str = ""  # "", "network", "system" or "device"
    kitchen_target: str = ""
    kitchen_width: int = 42  # characters per line: 42 on 80 mm paper, 32 on 58 mm; 0 for an office printer
    kitchen_display: bool = False  # also send orders to barista_app, for Barista KDS and OSD
    receipt_kind: str = ""
    receipt_target: str = ""
    receipt_width: int = 42
    receipt_auto: bool = True  # print after every sale
    receipt_footer: str = "Thank you!"
    drawer: bool = False  # a cash drawer is plugged into the receipt printer
    terminal: str = ""  # only "simulator", and only in the demo
    scanner_port: str = ""  # empty for a scanner that types like a keyboard
    submit_sales: bool = True  # not submit_invoices, which was saved as off before this became the default
    loyalty: bool = False  # accept loyalty cards: ERPNext's if it is used, otherwise the shop's own
    customer_screen: str = ""  # a screen's name, or "window"
    promo: bool = False  # show the pictures below beside the sale on the customer screen
    promo_images: list[str] = field(default_factory=list)

    @property
    def registered(self) -> bool:
        return self.id is not None

    @classmethod
    def _known(cls, raw: dict) -> dict:
        # Earlier versions had a single tax.
        if "shop_taxes" not in raw and float(raw.get("shop_tax_rate") or 0):
            tax = {"name": raw["shop_tax_name"], "rate": raw["shop_tax_rate"], "inclusive": raw["shop_tax_inclusive"]}
            raw = {**raw, "shop_taxes": [tax]}
        # Before this was a choice, being connected meant using it.
        raw = {"use_erpnext": bool(raw.get("site_url")), **raw}
        names = {f.name for f in fields(cls)}
        return {k: v for k, v in raw.items() if k in names}

    @classmethod
    def registers(cls, conn: sqlite3.Connection) -> list["Settings"]:
        """Every register kept on this computer."""
        return [
            cls(
                **{
                    **cls._known(json.loads(r["setup"])),
                    "id": r["id"], "register": r["code"], "register_name": r["name"], "created_at": r["created_at"],
                }
            )
            for r in conn.execute("SELECT * FROM registers ORDER BY name COLLATE NOCASE, id")
        ]

    @classmethod
    def import_file(cls, conn: sqlite3.Connection, folder: Path) -> None:
        """Earlier versions kept the setup in a file. Turn it into a register record."""
        old = folder / "settings.json"
        if not old.exists():
            return
        if not cls.registers(conn):
            settings = cls(**cls._known(json.loads(old.read_text("utf-8"))))
            settings.register_name = settings.register_name or settings.register
            settings.create(conn)
        old.replace(folder / "settings.json.imported")

    def _row(self) -> tuple[str, str, str]:
        setup = {k: v for k, v in asdict(self).items() if k not in ("id", "register", "register_name", "created_at")}
        return self.register, self.register_name, json.dumps(setup)

    def _saving(self, conn: sqlite3.Connection, sql: str, *args) -> sqlite3.Cursor:
        try:
            with conn:
                return conn.execute(sql, args)
        except sqlite3.IntegrityError:
            raise ValueError(f"Another register already uses the code {self.register}.") from None

    def create(self, conn: sqlite3.Connection) -> None:
        """Raises ValueError if the code is taken."""
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.id = self._saving(
            conn, "INSERT INTO registers (code, name, setup, created_at) VALUES (?, ?, ?, ?)", *self._row(), created
        ).lastrowid
        self.created_at = created

    def save(self, conn: sqlite3.Connection) -> None:
        if self.registered:  # otherwise there is no record to save into yet
            self._saving(conn, "UPDATE registers SET code = ?, name = ?, setup = ? WHERE id = ?", *self._row(), self.id)

    def shop_profile(self) -> dict:
        """The shop's own settings, in the same shape as a downloaded POS Profile."""
        taxes = [
            {
                "charge_type": "On Net Total", "account_head": t["name"], "description": f"{t['name']} {t['rate']}%",
                "rate": t["rate"], "amount": "0", "row_id": 0, "inclusive": t["inclusive"],
            }
            for t in self.shop_taxes
        ]
        return {
            "symbol": self.shop_symbol, "taxes": taxes, "round_total": False,
            "smallest_fraction": "0", "erpnext_major": 16,
        }

    def _keyring_user(self) -> str:
        return f"{self.api_key}@{self.site_url}"

    def get_secret(self) -> str:
        import keyring

        if not self.api_key:
            return ""
        return keyring.get_password(KEYRING_SERVICE, self._keyring_user()) or ""

    def set_secret(self, secret: str) -> None:
        import keyring

        keyring.set_password(KEYRING_SERVICE, self._keyring_user(), secret)
