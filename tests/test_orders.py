import json
import socket
import threading
from datetime import datetime
from decimal import Decimal as D

import pytest

from barista_pos import db as db_module
from barista_pos.config import Settings, check_register
from barista_pos.core.cart import Cart
from barista_pos.core.orders import DINE_IN, TO_GO, Order, OrderError, OrderStore, check_ready, kitchen_changes
from barista_pos.core.records import RecordError, Records
from barista_pos.core.totals import Line, calculate
from barista_pos.db import Database
from barista_pos.erpnext.pull import pull_catalog, rules_from_profile
from barista_pos.hardware.printer import PrinterError, send
from barista_pos.hardware.tickets import encode, kitchen_ticket
from test_erpnext import fake_site, lists


@pytest.fixture
def db():
    d = Database(":memory:")
    yield d
    d.close()


@pytest.fixture
def rec(db):
    return Records(db.conn)


def add_item(rec, code="LATTE", **kw):
    if not any(g["name"] == "Drinks" for g in rec.names("groups")):
        rec.save("groups", None, {"name": "Drinks"})
    return rec.save("items", None, {"item_code": code, "name": code.title(), "item_group": "Drinks", "rate": "180", "uom": "Nos"} | kw)


def floor(rec):
    area = rec.save("areas", None, {"name": "Main"})
    return [rec.save("tables", None, {"name": n, "area_id": area, "seats": 4}) for n in ("T1", "T2")], rec.save("servers", None, {"name": "Ben"})


def test_upgrade_from_first_version(tmp_path):
    path = tmp_path / "pos.db"
    import sqlite3

    conn = sqlite3.connect(path)
    conn.executescript(db_module.MIGRATIONS[0])
    conn.execute("INSERT INTO items (item_code, name, item_group, uom, rate) VALUES ('MUG', 'Mug', 'Mugs', 'Nos', '5')")
    conn.execute("INSERT INTO meta VALUES ('profile', ?)", (json.dumps({"name": "Main"}),))
    conn.execute("INSERT INTO payment_modes VALUES ('GCash', 'Bank', 1, 0)")
    conn.commit()
    conn.close()
    for _ in range(2):
        db = Database(path)
        assert db.item_by_barcode("MUG")["rate"] == D(5) and db.profile() == {"name": "Main"}
        assert Records(db.conn).get("items", "MUG")["locked"]
        assert [r["mode"] for r in db.payment_modes(True)] == ["GCash"]
        assert [r["mode"] for r in db.payment_modes()] == ["Cash", "Card", "Mobile payment", "Gift certificate"]
        db.close()


def test_standalone_shop(db, rec):
    add_item(rec, barcode="777")
    assert db.item_by_barcode("777")["rate"] == D(180) and db.groups() == ["Drinks"]
    assert [r["mode"] for r in db.payment_modes()] == ["Cash", "Card", "Mobile payment", "Gift certificate"]
    rules = rules_from_profile(Settings(
        shop_taxes=[{"name": "VAT", "rate": "12", "inclusive": False}, {"name": "Local", "rate": "1", "inclusive": False}]
    ).shop_profile())
    totals = calculate([Line(D(1), D(180))], rules)
    assert [r.amount for r in totals.taxes] == [D("21.60"), D("1.80")] and totals.payable == D("203.40")
    assert rules_from_profile(Settings().shop_profile()).taxes == []


def test_local_items_and_get_items(db, rec):
    add_item(rec, "LATTE")
    add_item(rec, "mug", barcode="999", rate="1")
    catalog = pull_catalog(fake_site(lists()), "Main")
    db.replace_catalog(catalog)
    assert db.item("LATTE")["rate"] == D(180) and not rec.get("items", "LATTE")["locked"]
    assert db.item("mug") is None and db.item_by_barcode("999")["rate"] == D(125)
    assert rec.get("items", "MUG")["locked"]
    with pytest.raises(RecordError, match="ERPNext"):
        rec.save("items", "MUG", {"item_code": "MUG", "name": "x", "item_group": "Mugs", "rate": 1, "uom": "Nos"})
    with pytest.raises(Exception):
        db.replace_catalog({**catalog, "items": catalog["items"][:1] * 2})
    assert db.item("LATTE") and db.item("MUG")


def test_record_rules(db, rec):
    add_item(rec, barcode="1")
    for bad, message in [
        ({"code": "latte"}, "already an item"), ({"rate": "x"}, "number"), ({"rate": "-1"}, "zero or more"),
        ({"rate": "NaN"}, "zero or more"), ({"name": " "}, "Enter the name"), ({"barcode": "1"}, "belongs to Latte"),
    ]:
        with pytest.raises(RecordError, match=message):
            add_item(rec, **({"code": "NEW"} | bad))
    (t1, _), ben = floor(rec)
    with pytest.raises(RecordError, match="already a table named t1"):
        rec.save("tables", None, {"name": "t1", "area_id": 1, "seats": 2})
    rec.save("tables", t1, {"name": "T1", "area_id": 1, "seats": 6})
    with pytest.raises(RecordError, match="tables first"):
        rec.set_active("areas", 1, False)
    with pytest.raises(RecordError, match="items to another group"):
        rec.delete("groups", 1)
    rec.save("groups", 1, {"name": "Coffee"})
    assert db.item("LATTE")["item_group"] == "Coffee"
    rec.set_active("groups", 1, False)
    assert db.item("LATTE") is None and db.find_items() == []
    rec.set_active("groups", 1, True)

    store, cart = OrderStore(db.conn), Cart()
    cart.add(db.item("LATTE"))
    order = Order(DINE_IN, t1, ben)
    store.save(order, cart)
    for kind, rid in (("tables", t1), ("servers", ben)):
        with pytest.raises(RecordError, match="open order"):
            rec.set_active(kind, rid, False)
    store.cancel(order.id)
    rec.set_active("servers", ben, False)
    for kind, rid in (("servers", ben), ("tables", t1), ("items", "LATTE")):
        with pytest.raises(RecordError, match="Deactivate it instead"):
            rec.delete(kind, rid)
    assert rec.names("servers") == []
    rec.delete("tables", rec.rows("tables", "T2")[0]["id"])


def test_order_life(tmp_path):
    db = Database(tmp_path / "pos.db")
    rec, store, cart = Records(db.conn), OrderStore(db.conn), Cart()
    add_item(rec), add_item(rec, "CAKE")
    (t1, t2), ben = floor(rec)
    order = Order(DINE_IN, t1, ben)
    store.save(order, cart)
    assert order.id is None and store.count_open() == 0  # looking at a table doesn't occupy it
    with pytest.raises(OrderError, match="item"):
        check_ready(order, cart)
    cart.add(db.item("LATTE")), cart.add(db.item("LATTE")), cart.add(db.item("CAKE"))
    store.save(order, cart)
    with pytest.raises(OrderError, match="server"):
        check_ready(Order(TO_GO), cart)

    other, other_cart = Order(DINE_IN, t1, ben), Cart()
    other_cart.add(db.item("CAKE"))
    with pytest.raises(OrderError, match="already has an open order"):
        store.save(other, other_cart)
    assert other.id is None and other_cart.lines[0].id is None
    other.table_id = t2
    store.save(other, other_cart)
    other.table_id = t1
    with pytest.raises(OrderError):
        store.save(other, other_cart)

    changes = kitchen_changes(cart)
    assert [(c.name, c.qty) for c in changes] == [("Latte", 2), ("Cake", 1)]
    store.mark_sent(order.id, changes)
    db.close()

    db = Database(tmp_path / "pos.db")  # as after a restart
    store = OrderStore(db.conn)
    order, cart.lines = store.load(order.id)
    assert kitchen_changes(cart) == []
    cart.set_qty(0, 1), cart.set_qty(1, 0), cart.add(db.item("LATTE")), cart.set_qty(0, 1)
    store.save(order, cart)
    assert {(c.name, c.qty) for c in kitchen_changes(cart, voids_only=True)} == {("Latte", -1), ("Cake", -1)}
    cart.add(db.item("CAKE"))  # put back before the void printed
    assert [(c.name, c.qty) for c in kitchen_changes(cart)] == [("Latte", -1)]
    cart.set_qty(0, 0), cart.set_qty(0, 0)
    store.save(order, cart)
    store.mark_sent(order.id, kitchen_changes(cart))
    assert store.count_open() == 1
    with pytest.raises(OrderError, match="closed"):
        store.load(order.id)
    db.close()


def test_ticket_bytes():
    data = kitchen_ticket("Table T2", "Ben", [("Latte", D("2.0")), ("Cake\x1dV\x00", D(-1))], datetime(2026, 1, 1, 9, 5))
    assert b"Table T2" in data and b"2 x Latte" in data and b"VOID 1 x Cake V" in data and b"Ben   09:05" in data
    assert data.count(b"\x1dV") == 1
    assert encode("Piña ő 茶") == b"Pi\xa4a o ?"


def test_network_printer():
    server = socket.create_server(("127.0.0.1", 0))
    got = []

    def accept():
        c, _ = server.accept()
        with c:
            while chunk := c.recv(4096):
                got.append(chunk)

    thread = threading.Thread(target=accept)
    thread.start()
    port = server.getsockname()[1]
    send("network", f"127.0.0.1:{port}", b"hello")
    thread.join(5)
    server.close()
    assert b"".join(got) == b"hello"
    for kind, target in (("network", f"127.0.0.1:{port}"), ("network", "x:y"), ("", "x"), ("network", ""), ("device", "/nope/x")):
        with pytest.raises(PrinterError):
            send(kind, target, b"x", timeout=1)


def test_register_records(tmp_path):
    db = Database(tmp_path / "pos.db")
    Settings(cashier="x").save(db.conn)  # nothing to save into until created
    assert Settings.registers(db.conn) == []
    bar = Settings(register="BAR", register_name="Bar", industry="hospitality", kitchen_target="k")
    bar.create(db.conn)
    front = Settings(register="REG1", register_name="Front")
    front.create(db.conn)
    bar.dark = True
    bar.save(db.conn)
    assert Settings.registers(db.conn) == [bar, front]
    clash = Settings(register="bar", register_name="Other")
    with pytest.raises(ValueError, match="already uses"):
        clash.create(db.conn)
    assert not clash.registered
    db.close()


def test_old_settings_file_becomes_a_register(tmp_path):
    old = {"register": "REG7", "site_url": "https://x.test", "cashier": "Ana", "gone": 1}
    (tmp_path / "settings.json").write_text(json.dumps(old))
    for _ in range(2):
        db = Database(tmp_path / "pos.db")
        Settings.import_file(db.conn, tmp_path)
        [s] = Settings.registers(db.conn)
        assert (s.register, s.register_name, s.site_url, s.cashier) == ("REG7", "REG7", "https://x.test", "Ana")
        db.close()
    assert not (tmp_path / "settings.json").exists()


def test_single_tax_setup_is_kept(tmp_path):
    db = Database(tmp_path / "pos.db")
    for code, rate in (("A1", "12"), ("B1", "0")):
        setup = json.dumps({"shop_tax_name": "VAT", "shop_tax_rate": rate, "shop_tax_inclusive": True})
        db.conn.execute("INSERT INTO registers (code, name, setup, created_at) VALUES (?, ?, ?, '')", (code, code, setup))
    a, b = Settings.registers(db.conn)
    assert a.shop_taxes == [{"name": "VAT", "rate": "12", "inclusive": True}] and b.shop_taxes == []
    a.shop_taxes = []
    a.save(db.conn)
    assert Settings.registers(db.conn)[0].shop_taxes == []
    db.close()


def test_register_checks():
    assert check_register(" Front ", " reg-1 ") == ("Front", "REG-1")
    for name, code in (("", "REG1"), ("x" * 61, "REG1"), ("A", ""), ("A", "R"), ("A", "REG 1"), ("A", "RÉG1")):
        with pytest.raises(ValueError):
            check_register(name, code)


def test_find_printers(tmp_path):
    from barista_pos.hardware.find_printers import _queues, _usb_devices

    out = {
        "-e": "Front_POS\nOffice\nShared\n",
        "-v": "device for Front_POS: usb://EPSON/TM-T82\ndevice for Office: ipp://10.0.0.9/ipp\n",
        "-p": "printer Front_POS is idle.  enabled since today\nprinter Office disabled since today -\n",
    }
    assert [(p["target"], p["name"], p["note"]) for p in _queues(out.get)] == [
        ("Front_POS", "Front POS", "USB"), ("Office", "Office", "Paused"), ("Shared", "Shared", ""),
    ]
    assert _queues(lambda option: "") == []
    dev, info = tmp_path / "dev", tmp_path / "sys"
    dev.mkdir(), (dev / "lp0").touch(), (dev / "lp1").touch()
    (info / "lp0" / "device").mkdir(parents=True)
    (info / "lp0" / "device" / "ieee1284_id").write_text("MFG:EPSON;CMD:ESC/POS;MDL:TM-T20;CLS:PRINTER;")
    found = _usb_devices(dev, info)
    assert [(p["kind"], p["name"], p["note"]) for p in found] == [
        ("device", "EPSON TM-T20", "USB"), ("device", "USB printer lp1", "USB"),
    ]
    assert found[0]["target"] == str(dev / "lp0")


def test_receipt_printers_are_recognised():
    from barista_pos.hardware.find_printers import looks_like_receipt_printer as receipt_printer

    for name in ("EPSON TM-T82 Receipt", "EPSON_TM_T20III", "POS-80", "XP-80C", "Xprinter XP-58", "Star TSP143", "BIXOLON SRP-350", "Thermal"):
        assert receipt_printer(name), name
    for name in ("HP Smart Tank 580-590 series", "EPSON L3210 Series", "Canon G3010", "Brother HL-L2350DW", "Microsoft Print to PDF", "Post room"):
        assert not receipt_printer(name), name
