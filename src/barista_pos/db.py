"""Local SQLite store. Money is kept as text so it never becomes a float."""

import json
import sqlite3
from decimal import Decimal
from pathlib import Path

# Each entry upgrades the database by one version. Never edit one that has shipped; add another.
MIGRATIONS = [
    """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS items (
    item_code TEXT PRIMARY KEY, name TEXT NOT NULL, item_group TEXT NOT NULL,
    uom TEXT NOT NULL, rate TEXT, image TEXT NOT NULL DEFAULT '',
    tax_rates TEXT NOT NULL DEFAULT '{}', tracked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS items_group ON items (item_group, name);
CREATE TABLE IF NOT EXISTS barcodes (
    barcode TEXT PRIMARY KEY, item_code TEXT NOT NULL, uom TEXT NOT NULL, rate TEXT
);
CREATE TABLE IF NOT EXISTS payment_modes (
    mode TEXT PRIMARY KEY, type TEXT NOT NULL, is_default INTEGER NOT NULL, position INTEGER NOT NULL
);
""",
    """
ALTER TABLE items ADD COLUMN source TEXT NOT NULL DEFAULT 'erpnext';
ALTER TABLE items ADD COLUMN active INTEGER NOT NULL DEFAULT 1;
ALTER TABLE barcodes ADD COLUMN source TEXT NOT NULL DEFAULT 'erpnext';
CREATE TABLE item_groups (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    source TEXT NOT NULL DEFAULT 'local', active INTEGER NOT NULL DEFAULT 1
);
INSERT OR IGNORE INTO item_groups (name, source) SELECT DISTINCT item_group, 'erpnext' FROM items;
INSERT INTO payment_modes SELECT 'Cash', 'Cash', 1, 0 WHERE NOT EXISTS (SELECT 1 FROM payment_modes);
INSERT INTO payment_modes SELECT 'Card', 'Bank', 0, 1 WHERE (SELECT COUNT(*) FROM payment_modes) = 1
    AND NOT EXISTS (SELECT 1 FROM meta WHERE key = 'profile');
CREATE TABLE cashiers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE servers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE areas (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    position INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE dining_tables (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    area_id INTEGER NOT NULL REFERENCES areas (id), seats INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'paid', 'cancelled')),
    order_type TEXT NOT NULL CHECK (order_type IN ('retail', 'dine_in', 'to_go')),
    table_id INTEGER REFERENCES dining_tables (id), server_id INTEGER REFERENCES servers (id),
    cashier_id INTEGER REFERENCES cashiers (id), customer_name TEXT NOT NULL DEFAULT '',
    opened_at TEXT NOT NULL, closed_at TEXT, receipt_no TEXT UNIQUE,
    CHECK (order_type <> 'dine_in' OR table_id IS NOT NULL)
);
CREATE UNIQUE INDEX one_open_order_per_table ON orders (table_id) WHERE status = 'open';
CREATE TABLE order_lines (
    id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    item_code TEXT NOT NULL, name TEXT NOT NULL, uom TEXT NOT NULL, rate TEXT NOT NULL,
    qty TEXT NOT NULL, sent_qty TEXT NOT NULL DEFAULT '0', tax_rates TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX order_lines_order ON order_lines (order_id);
CREATE INDEX order_lines_item ON order_lines (item_code);
""",
    """
-- Registers kept on this computer. `setup` is the rest of the Settings object as JSON.
CREATE TABLE registers (
    id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
    setup TEXT NOT NULL, created_at TEXT NOT NULL
);
ALTER TABLE orders ADD COLUMN register_id INTEGER REFERENCES registers (id);
""",
]

ITEM_COLUMNS = "item_code, name, item_group, uom, rate, image, tax_rates, tracked"
SELLABLE = (
    "active = 1 AND NOT EXISTS (SELECT 1 FROM item_groups g WHERE g.name = item_group AND g.active = 0)"
)


class Database:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(path, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("This data was made by a newer version of Barista POS. Update the app.")
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            try:
                self.conn.executescript(f"BEGIN IMMEDIATE; {script}; PRAGMA user_version = {number}; COMMIT;")
            except Exception:
                if self.conn.in_transaction:
                    self.conn.rollback()
                raise

    def close(self) -> None:
        self.conn.close()

    def replace_catalog(self, catalog: dict) -> None:
        """Swap in a full download, keeping hand-added items ERPNext doesn't have.

        All or nothing: on any error the old catalog stays.
        """
        codes = [(i["item_code"], i["item_code"]) for i in catalog["items"]]
        groups = [(name,) for name in sorted({i["item_group"] for i in catalog["items"]})]
        with self.conn:
            self.conn.execute("DELETE FROM barcodes WHERE source = 'erpnext'")
            self.conn.execute("DELETE FROM items WHERE source = 'erpnext'")
            # A local item that now exists in ERPNext gives way to it, but keeps its barcode.
            self.conn.executemany("UPDATE barcodes SET item_code = ? WHERE item_code = ? COLLATE NOCASE", codes)
            self.conn.executemany(
                "DELETE FROM items WHERE item_code = ? COLLATE NOCASE", [(c,) for c, _ in codes]
            )
            self.conn.execute("DELETE FROM item_groups WHERE source = 'erpnext'")
            self.conn.executemany(
                "INSERT INTO item_groups (name, source) VALUES (?, 'erpnext') "
                "ON CONFLICT (name) DO UPDATE SET source = 'erpnext', active = 1",
                groups,
            )
            # Hand-added items may sit in a group ERPNext no longer returns.
            self.conn.execute("INSERT OR IGNORE INTO item_groups (name) SELECT DISTINCT item_group FROM items")
            self.conn.execute("DELETE FROM payment_modes")
            self.conn.executemany(
                f"INSERT INTO items ({ITEM_COLUMNS}) VALUES "
                "(:item_code, :name, :item_group, :uom, :rate, :image, :tax_rates, :tracked)",
                [
                    {
                        **item,
                        "rate": _text(item["rate"]),
                        "tax_rates": json.dumps(item["tax_rates"], default=str),
                        "tracked": int(item["tracked"]),
                    }
                    for item in catalog["items"]
                ],
            )
            self.conn.executemany(
                "INSERT OR REPLACE INTO barcodes (barcode, item_code, uom, rate) "
                "VALUES (:barcode, :item_code, :uom, :rate)",
                [{**b, "rate": _text(b["rate"])} for b in catalog["barcodes"]],
            )
            self.conn.executemany(
                "INSERT INTO payment_modes VALUES (:mode, :type, :is_default, :position)",
                [{**m, "position": i} for i, m in enumerate(catalog["payment_modes"])],
            )
            self._set_meta("profile", catalog["profile"])

    def _set_meta(self, key: str, value) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value, default=str)))

    def profile(self) -> dict | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = 'profile'").fetchone()
        return json.loads(row["value"]) if row else None

    def groups(self) -> list[str]:
        rows = self.conn.execute(f"SELECT DISTINCT item_group FROM items WHERE {SELLABLE} ORDER BY item_group COLLATE NOCASE")
        return [r["item_group"] for r in rows]

    def count_items(self) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM items WHERE {SELLABLE}").fetchone()[0]

    def find_items(self, text: str = "", group: str = "", limit: int = 60, offset: int = 0) -> list[dict]:
        where, args = [SELLABLE], []
        for word in text.split():
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(name LIKE ? ESCAPE '\\' OR item_code LIKE ? ESCAPE '\\')")
            args += [like, like]
        if group:
            where.append("item_group = ?")
            args.append(group)
        rows = self.conn.execute(
            f"SELECT {ITEM_COLUMNS} FROM items WHERE {' AND '.join(where)} "
            "ORDER BY name COLLATE NOCASE, item_code LIMIT ? OFFSET ?",
            [*args, limit, offset],
        )
        return [_item(r) for r in rows]

    def item(self, item_code: str) -> dict | None:
        row = self.conn.execute(
            f"SELECT {ITEM_COLUMNS} FROM items WHERE item_code = ? AND {SELLABLE}", (item_code,)
        ).fetchone()
        return _item(row) if row else None

    def item_by_barcode(self, code: str) -> dict | None:
        """Look up a barcode, then an exact item code."""
        row = self.conn.execute(
            # A hand-added barcode always sells the item in its own unit and price.
            "SELECT i.item_code, i.name, i.item_group, i.image, i.tax_rates, i.tracked, "
            "CASE b.source WHEN 'local' THEN i.uom ELSE b.uom END AS uom, "
            "CASE b.source WHEN 'local' THEN i.rate ELSE b.rate END AS rate "
            f"FROM barcodes b JOIN items i USING (item_code) WHERE b.barcode = ? AND {SELLABLE}",
            (code,),
        ).fetchone()
        return _item(row) if row else self.item(code)


def _text(value) -> str | None:
    return None if value is None else str(value)


def _item(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["rate"] = None if item["rate"] is None else Decimal(item["rate"])
    item["tax_rates"] = json.loads(item["tax_rates"])
    item["tracked"] = bool(item["tracked"])
    return item
