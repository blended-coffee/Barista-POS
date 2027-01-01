"""Data the user keeps by hand: items, groups, payment modes, loyalty cards, cashiers, servers, areas and tables."""

import hashlib
import hmac
import os
import sqlite3
from decimal import Decimal, InvalidOperation

LIST_LIMIT = 300
MODE_TYPES = {"Cash": "Cash", "Bank": "Card", "General": "E-wallet or transfer", "Gift": "Gift certificate"}
PIN_SET = "****"  # stands for a PIN that is set, which is never shown


class RecordError(Exception):
    """Message is shown next to the form."""


def _f(key, label, kind="text", required=True, **extra) -> dict:
    return {"key": key, "label": label, "kind": kind, "required": required, "fixed": False, **extra}


KINDS = {
    "items": {
        "label": "Items", "one": "item", "table": "items", "hospitality": False,
        "fields": [
            _f("item_code", "Code", fixed=True),
            _f("name", "Name"),
            _f("item_group", "Group", "choice"),
            _f("rate", "Price", "money"),
            _f("uom", "Unit", initial="Nos"),
            _f("barcode", "Barcode", required=False),
            _f("image", "Picture", "picture", required=False),
        ],
    },
    "groups": {
        "label": "Groups", "one": "group", "table": "item_groups", "hospitality": False,
        "fields": [_f("name", "Name")],
    },
    "modes": {
        "label": "Payments", "one": "payment mode", "table": "modes", "hospitality": False,
        "fields": [_f("name", "Name"), _f("type", "Works like", "choice", initial="General")],
    },
    "cards": {
        "label": "Loyalty cards", "one": "loyalty card", "table": "loyalty_cards", "hospitality": False,
        "fields": [_f("name", "Card number"), _f("holder", "Customer", required=False)],
    },
    "cashiers": {
        "label": "Cashiers", "one": "cashier", "table": "cashiers", "hospitality": False,
        "fields": [_f("name", "Name"), _f("pin", "PIN, 4 to 8 digits", "pin", required=False)],
    },
    "servers": {
        "label": "Servers", "one": "server", "table": "servers", "hospitality": True,
        "fields": [_f("name", "Name")],
    },
    "areas": {
        "label": "Areas", "one": "area", "table": "areas", "hospitality": True,
        "fields": [_f("name", "Name"), _f("position", "Order on screen", "number", required=False)],
    },
    "tables": {
        "label": "Tables", "one": "table", "table": "dining_tables", "hospitality": True,
        "fields": [
            _f("name", "Name"), _f("area_id", "Area", "choice"), _f("seats", "Seats", "number", initial="4"),
        ],
    },
}


def _hash(pin: str, salt: bytes) -> str:
    return salt.hex() + ":" + hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 200_000).hex()


def clean(kind: str, values: dict) -> dict:
    """Checked and converted form values."""
    out = {}
    for f in KINDS[kind]["fields"]:
        text = str(values.get(f["key"]) or "").strip()
        if not text:
            if f["required"]:
                raise RecordError(f"Enter the {f['label'].lower()}.")
            out[f["key"]] = 0 if f["kind"] == "number" else ""
            continue
        if f["kind"] == "money":
            try:
                amount = Decimal(text.replace(",", ""))
            except InvalidOperation:
                raise RecordError(f"Enter the {f['label'].lower()} as a number.") from None
            if not amount.is_finite() or not 0 <= amount < 10**9:
                raise RecordError(f"Enter a {f['label'].lower()} of zero or more.")
            text = str(amount)
        elif f["kind"] == "number":
            if not (text.isascii() and text.isdigit() and len(text) <= 4):
                raise RecordError(f"Enter {f['label'].lower()} as a whole number.")
            text = int(text)
        elif f["kind"] == "pin" and text != PIN_SET:
            if not (text.isascii() and text.isdigit() and 4 <= len(text) <= 8):
                raise RecordError("Clear the PIN, then enter 4 to 8 digits.")
            text = _hash(text, os.urandom(16))
        elif len(text) > 140:
            raise RecordError(f"The {f['label'].lower()} is too long.")
        out[f["key"]] = text
    return out


class Records:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _one(self, sql: str, *args):
        return self.conn.execute(sql, args).fetchone()

    def names(self, kind: str) -> list[dict]:
        """Active records, for choosing from."""
        table = KINDS[kind]["table"]
        order = "position, name COLLATE NOCASE" if kind == "areas" else "name COLLATE NOCASE"
        return [
            {"id": r["id"], "name": r["name"]}
            for r in self.conn.execute(f"SELECT id, name FROM {table} WHERE active = 1 ORDER BY {order}")
        ]

    def has_pin(self, cashier: str) -> bool:
        return bool(self._one("SELECT 1 FROM cashiers WHERE name = ? AND pin <> ''", cashier))

    def pin_matches(self, cashier: str, pin: str) -> bool:
        row = self._one("SELECT pin FROM cashiers WHERE name = ?", cashier)
        if not row or not row["pin"]:
            return True
        return hmac.compare_digest(row["pin"], _hash(pin, bytes.fromhex(row["pin"].split(":")[0])))

    def rows(self, kind: str, text: str = "") -> list[dict]:
        like = "%" + text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        if kind == "items":
            sql = (
                "SELECT item_code AS id, name, item_group AS note, rate, active, source FROM items "
                "WHERE (name LIKE :t ESCAPE '\\' OR item_code LIKE :t ESCAPE '\\') "
                "ORDER BY active DESC, source DESC, name COLLATE NOCASE"
            )
        elif kind == "tables":
            sql = (
                "SELECT t.id, t.name, a.name || ', ' || t.seats || ' seats' AS note, t.active FROM dining_tables t "
                "JOIN areas a ON a.id = t.area_id WHERE t.name LIKE :t ESCAPE '\\' "
                "ORDER BY t.active DESC, a.position, a.name, t.name COLLATE NOCASE"
            )
        elif kind == "cards":
            sql = (
                "SELECT c.id, c.name, c.active, (SELECT COALESCE(SUM(points), 0) FROM loyalty_entries WHERE card_id = c.id) "
                "|| ' points' || CASE c.holder WHEN '' THEN '' ELSE ', ' || c.holder END AS note FROM loyalty_cards c "
                "WHERE c.name LIKE :t ESCAPE '\\' OR c.holder LIKE :t ESCAPE '\\' "
                "ORDER BY c.active DESC, c.name COLLATE NOCASE"
            )
        else:
            extra = {"groups": ", source", "modes": ", source, local, type AS note"}.get(kind, "")
            sql = (
                f"SELECT id, name, active{extra} FROM {KINDS[kind]['table']} WHERE name LIKE :t ESCAPE '\\' "
                f"ORDER BY active DESC{', position' if kind == 'areas' else ''}, name COLLATE NOCASE"
            )
        found = self.conn.execute(f"{sql} LIMIT {LIST_LIMIT}", {"t": like})
        rows = [{"note": "", "rate": None, "source": "", **dict(r)} for r in found]
        if kind == "modes":
            for r in rows:
                r["note"] = MODE_TYPES[r["note"]]
        return rows

    def get(self, kind: str, record_id) -> dict:
        key = "item_code" if kind == "items" else "id"
        row = self._one(f"SELECT * FROM {KINDS[kind]['table']} WHERE {key} = ?", record_id)
        if not row:
            raise RecordError("That record no longer exists.")
        # What a payment mode works like is decided here, even for ERPNext's.
        out = {**dict(row), "locked": kind != "modes" and dict(row).get("source") == "erpnext"}
        if kind == "items":
            barcode = self._one("SELECT barcode FROM barcodes WHERE item_code = ? ORDER BY source DESC", record_id)
            out["barcode"] = barcode["barcode"] if barcode else ""
        if out.get("pin"):
            out["pin"] = PIN_SET
        return out

    def save(self, kind: str, record_id, values: dict):
        """Add (record_id empty) or change a record. Returns its id."""
        spec = KINDS[kind]
        keep_pin = kind == "cashiers" and values.get("pin", PIN_SET) == PIN_SET
        values = clean(kind, values)
        if keep_pin:
            del values["pin"]
        old = self.get(kind, record_id) if record_id else None
        if old and old["locked"]:
            raise RecordError(f"This {spec['one']} comes from ERPNext. Change it there, then press Sync ERPNext.")
        if kind == "items":
            return self._save_item(old, values)
        if kind == "modes" and values["type"] not in MODE_TYPES:
            raise RecordError("Choose what it works like.")
        if kind == "modes" and old and old["source"] == "erpnext" and values["name"] != old["name"]:
            raise RecordError("This name comes from ERPNext, so it can't be changed here.")
        clash = self._one(
            f"SELECT * FROM {spec['table']} WHERE name = ? COLLATE NOCASE AND id IS NOT ?",
            values["name"], record_id or None,
        )
        if clash and kind == "modes" and not old and not clash["local"]:
            # Known from ERPNext only. Now it is the shop's own as well.
            with self.conn:
                self.conn.execute("UPDATE modes SET local = 1, active = 1, type = ? WHERE id = ?", (values["type"], clash["id"]))
            return clash["id"]
        if clash:
            hint = "" if clash["active"] else " It is deactivated; you can activate it again."
            raise RecordError(f"There is already a {spec['one']} named {values['name']}.{hint}")
        columns = list(values)
        with self.conn:
            if old:
                self.conn.execute(
                    f"UPDATE {spec['table']} SET {', '.join(c + ' = ?' for c in columns)} WHERE id = ?",
                    (*values.values(), record_id),
                )
                if kind == "groups":
                    self.conn.execute(
                        "UPDATE items SET item_group = ? WHERE item_group = ?", (values["name"], old["name"])
                    )
                return record_id
            return self.conn.execute(
                f"INSERT INTO {spec['table']} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                tuple(values.values()),
            ).lastrowid

    def _save_item(self, old: dict | None, values: dict) -> str:
        barcode = values.pop("barcode")
        code = old["item_code"] if old else values["item_code"]
        if not old and self._one("SELECT 1 FROM items WHERE item_code = ? COLLATE NOCASE", code):
            raise RecordError(f"There is already an item with the code {code}.")
        if barcode:
            clash = self._one(
                "SELECT i.name FROM barcodes b JOIN items i USING (item_code) "
                "WHERE b.barcode = ? AND b.item_code <> ?", barcode, code,
            )
            if clash:
                raise RecordError(f"That barcode already belongs to {clash['name']}.")
        values["item_code"] = code
        with self.conn:
            if old:
                self.conn.execute(
                    "UPDATE items SET name = :name, item_group = :item_group, rate = :rate, uom = :uom, "
                    "image = :image WHERE item_code = :item_code", values,
                )
            else:
                self.conn.execute(
                    "INSERT INTO items (item_code, name, item_group, rate, uom, image, source) "
                    "VALUES (:item_code, :name, :item_group, :rate, :uom, :image, 'local')", values,
                )
            self.conn.execute("DELETE FROM barcodes WHERE item_code = ?", (code,))
            if barcode:
                self.conn.execute(
                    "INSERT OR REPLACE INTO barcodes (barcode, item_code, uom, source) VALUES (?, ?, ?, 'local')",
                    (barcode, code, values["uom"]),
                )
        return code

    def set_active(self, kind: str, record_id, active: bool) -> None:
        record = self.get(kind, record_id)
        if record["locked"]:
            raise RecordError("This comes from ERPNext. Change it there, then press Sync ERPNext.")
        if not active:
            self._check_free(kind, record)
        elif kind == "tables" and not self.get("areas", record["area_id"])["active"]:
            raise RecordError("Activate its area first.")
        key = "item_code" if kind == "items" else "id"
        with self.conn:
            self.conn.execute(
                f"UPDATE {KINDS[kind]['table']} SET active = ? WHERE {key} = ?", (int(active), record_id)
            )

    def _check_free(self, kind: str, record: dict) -> None:
        if kind == "modes":
            # With and without ERPNext there has to be a way to pay.
            for used, mine in (("local = 1", record["local"]), ("profile_position IS NOT NULL", record["profile_position"] is not None)):
                if mine and not self._one(f"SELECT 1 FROM modes WHERE active = 1 AND {used} AND id <> ?", record["id"]):
                    raise RecordError("Keep at least one payment mode.")
        column = {"tables": "table_id", "servers": "server_id"}.get(kind)
        if column and self._one(f"SELECT 1 FROM orders WHERE status = 'open' AND {column} = ?", record["id"]):
            raise RecordError(f"{record['name']} has an open order. Close it first.")
        if kind == "areas" and self._one(
            "SELECT 1 FROM dining_tables WHERE active = 1 AND area_id = ?", record["id"]
        ):
            raise RecordError("Move or deactivate this area's tables first.")

    def delete(self, kind: str, record_id) -> None:
        record = self.get(kind, record_id)
        if record["locked"]:
            raise RecordError("This comes from ERPNext and can't be deleted here.")
        used = RecordError(f"{record['name']} has been used, so it can't be deleted. Deactivate it instead.")
        if kind == "items" and self._one("SELECT 1 FROM order_lines WHERE item_code = ?", record_id):
            raise used
        if kind == "modes":
            if record["source"] == "erpnext":
                raise RecordError("This comes from ERPNext. Deactivate it instead.")
            if self._one("SELECT 1 FROM payments WHERE mode = ?", record["name"]):
                raise used
            if record["active"]:
                self._check_free(kind, record)
        if kind == "groups" and self._one("SELECT 1 FROM items WHERE item_group = ?", record["name"]):
            raise RecordError("Move this group's items to another group first.")
        try:
            with self.conn:
                if kind == "items":
                    self.conn.execute("DELETE FROM barcodes WHERE item_code = ?", (record_id,))
                key = "item_code" if kind == "items" else "id"
                self.conn.execute(f"DELETE FROM {KINDS[kind]['table']} WHERE {key} = ?", (record_id,))
        except sqlite3.IntegrityError:
            raise used from None
