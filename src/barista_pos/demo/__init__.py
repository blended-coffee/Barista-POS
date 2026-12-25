"""Sample shop for `barista-pos --demo`. Uses its own temporary data; nothing reaches ERPNext."""

import shutil
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from ..core.cart import Cart
from ..core.orders import Order, OrderStore, kitchen_changes
from ..core.records import Records
from ..erpnext.pull import image_path

HERE = Path(__file__).parent

ITEMS = [
    ("MUG-WHT", "Stoneware mug, white", "Mugs", "325.00", "mug"),
    ("MUG-TRV", "Travel tumbler 350 ml", "Mugs", "895.00", "tumbler"),
    ("CUP-ESP", "Espresso cup, set of 2", "Mugs", "480.00", "cup"),
    ("BNS-HSE", "House blend beans 250 g", "Beans", "380.00", "bag"),
    ("BNS-DRK", "Dark roast beans 250 g", "Beans", "395.00", "bag"),
    ("BNS-DCF", "Decaf beans 250 g", "Beans", "420.00", ""),
    ("EQP-DRP", "Ceramic dripper, size 02", "Equipment", "650.00", "dripper"),
    ("EQP-KTL", "Gooseneck kettle 1 L", "Equipment", "1950.00", "kettle"),
    ("EQP-FLT", "Paper filters, pack of 100", "Equipment", "180.00", ""),
    ("EQP-SCL", "Brewing scale with timer", "Equipment", "1480.00", ""),
    ("EQP-GRN", "Hand grinder, steel burr", "Equipment", "2750.00", ""),
    ("GFT-CRD", "Gift card 500", "Gifts", "500.00", ""),
    ("GFT-BOX", "Starter gift box", "Gifts", "1650.00", ""),
    ("GFT-TOT", "Canvas tote bag", "Gifts", "290.00", ""),
]


def load_floor(db) -> None:
    """Areas, tables, servers and two open orders, for hospitality mode."""
    records, store = Records(db.conn), OrderStore(db.conn)
    servers = [records.save("servers", None, {"name": n}) for n in ("Ben", "Carla", "Dee")]
    tables = []
    for position, (area, names) in enumerate((("Main", 6), ("Patio", 4))):
        area_id = records.save("areas", None, {"name": area, "position": position})
        for n in range(1, names + 1):
            values = {"name": f"{area[0]}{n}", "area_id": area_id, "seats": 2 if n % 3 == 0 else 4}
            tables.append(records.save("tables", None, values))
    ago = lambda minutes: (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")  # noqa: E731
    for order, codes in (
        (Order("dine_in", tables[1], servers[0], opened_at=ago(42)), ("CUP-ESP", "CUP-ESP", "BNS-HSE")),
        (Order("to_go", None, servers[1], customer_name="Marco", opened_at=ago(6)), ("MUG-TRV",)),
    ):
        cart = Cart()
        for code in codes:
            cart.add(db.item(code))
        store.save(order, cart)
        store.mark_sent(order.id, kitchen_changes(cart))


def load(db, images: Path) -> None:
    images.mkdir(parents=True, exist_ok=True)
    for _, _, _, _, art in ITEMS:
        if art:
            shutil.copyfile(HERE / f"{art}.svg", image_path(images, f"{art}.svg"))
    db.replace_catalog(
        {
            "items": [
                {
                    "item_code": code, "name": name, "item_group": group, "uom": "Nos",
                    "rate": Decimal(rate), "image": f"{art}.svg" if art else "",
                    "tax_rates": {}, "tracked": False,
                }
                for code, name, group, rate, art in ITEMS
            ],
            "barcodes": [
                {"barcode": f"48000000{n:05d}", "item_code": i[0], "uom": "Nos", "rate": Decimal(i[3])}
                for n, i in enumerate(ITEMS, 1)
            ],
            "payment_modes": [
                {"mode": "Cash", "type": "Cash", "is_default": 1},
                {"mode": "Card", "type": "Bank", "is_default": 0},
            ],
            "profile": None,  # currency and taxes come from the register's own setup
        }
    )
