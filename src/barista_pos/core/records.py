"""Data the user keeps by hand: items, groups, cashiers, servers, areas and tables."""

import sqlite3
from decimal import Decimal, InvalidOperation

LIST_LIMIT = 300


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
    "cashiers": {
        "label": "Cashiers", "one": "cashier", "table": "cashiers", "hospitality": False,
        "fields": [_f("name", "Name")],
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
        else:
            extra = ", source" if kind == "groups" else ""
            sql = (
                f"SELECT id, name, active{extra} FROM {KINDS[kind]['table']} WHERE name LIKE :t ESCAPE '\\' "
                f"ORDER BY active DESC{', position' if kind == 'areas' else ''}, name COLLATE NOCASE"
            )
        found = self.conn.execute(f"{sql} LIMIT {LIST_LIMIT}", {"t": like})
        return [{"note": "", "rate": None, "source": "", **dict(r)} for r in found]

    def get(self, kind: str, record_id) -> dict:
        key = "item_code" if kind == "items" else "id"
        row = self._one(f"SELECT * FROM {KINDS[kind]['table']} WHERE {key} = ?", record_id)
        if not row:
            raise RecordError("That record no longer exists.")
        out = {**dict(row), "locked": dict(row).get("source") == "erpnext"}
        if kind == "items":
            barcode = self._one("SELECT barcode FROM barcodes WHERE item_code = ? ORDER BY source DESC", record_id)
            out["barcode"] = barcode["barcode"] if barcode else ""
        return out

    def save(self, kind: str, record_id, values: dict):
        """Add (record_id empty) or change a record. Returns its id."""
        spec = KINDS[kind]
        values = clean(kind, values)
        old = self.get(kind, record_id) if record_id else None
        if old and old["locked"]:
            raise RecordError(f"This {spec['one']} comes from ERPNext. Change it there, then get items again.")
        if kind == "items":
            return self._save_item(old, values)
        clash = self._one(
            f"SELECT active FROM {spec['table']} WHERE name = ? COLLATE NOCASE AND id IS NOT ?",
            values["name"], record_id or None,
        )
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
            raise RecordError("This comes from ERPNext. Change it there, then get items again.")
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
