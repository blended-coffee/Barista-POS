"""Payment and the Orders screen in the real window."""

import json
import os
import subprocess
import sys
from decimal import Decimal as D
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

from barista_pos.config import Settings
from barista_pos.core.records import Records
from barista_pos.db import Database
from barista_pos.hardware.terminal import Result, Simulator
from barista_pos.hardware.tickets import OPEN_DRAWER
from barista_pos.ui import backend as backend_module
from barista_pos.ui import floor as floor_module
from barista_pos.ui import sales as sales_module
from test_hospitality_ui import find, press, reveal, settle
from test_ui import register, running, scan


@pytest.fixture
def paper(monkeypatch):
    out = []
    monkeypatch.setattr(sales_module, "send", lambda kind, target, data: out.append(data))
    monkeypatch.setattr(Simulator, "delay", 0)
    return out


def shop(folder, **setup):
    register(folder, cashier="Ana", receipt_kind="network", receipt_target="x", drawer=True, **setup)
    return running(folder, demo=True)


def printed(backend):
    backend.sales.printers.waitForDone()
    QTest.qWait(30)


def charge(backend, amount):
    assert backend.pay.charge("Card", amount) == ""
    backend.pay.terminals.waitForDone()
    QTest.qWait(30)


def test_cash_sale_by_keyboard_and_buttons(tmp_path, paper):
    with shop(tmp_path) as (backend, window, messages):
        backend.addItem("MUG-WHT")
        QTest.keyClick(window, Qt.Key_F12)
        QTest.qWait(250)
        assert backend.pay.state["due"] == "325.00"
        scan(window, "48000004")  # neither an item nor an amount of money
        assert messages.pop()[1] == "Finish this payment before scanning."
        assert len(backend.cart.lines) == 1 and backend.pay.state["payments"] == []
        press(window, "5"), press(window, "0"), press(window, "0")
        press(window, "Take cash")
        assert backend.pay.state["done"] and backend.pay.state["change"] == "175.00"
        printed(backend)
        assert len(paper) == 1 and OPEN_DRAWER in paper[0] and b"REG1-000001" in paper[0]
        assert backend.cart.lines == []
        press(window, "Next sale")
        assert not backend.pay.state["active"] and messages == []
        scan(window, "4800000000004")
        assert len(backend.cart.lines) == 1


def test_split_and_back(tmp_path, paper):
    with shop(tmp_path) as (backend, window, messages):
        backend.addItem("MUG-WHT")
        backend.pay.start()
        assert backend.pay.take("Card", "400", "A1") and backend.pay.take("Card", "100", "")
        assert backend.pay.take("Cash", "0", "") and backend.pay.take("Cash", "1.005", "") and backend.pay.take("Cash", "x", "")
        assert backend.pay.take("Card", "100", "A1") == "" and backend.pay.state["due"] == "225.00"
        press(window, "Back")
        assert backend.pay.state["active"] and messages[-1][1] == "Remove the payments first."
        press(window, "Remove")
        press(window, "Remove")  # refund confirmed
        press(window, "Back")
        assert not backend.pay.state["active"] and len(backend.cart.lines) == 1
        assert backend.db.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        backend.addItem("MUG-WHT")
        backend.pay.start()
        assert backend.pay.state["due"] == "650.00"
        backend.pay.take("Card", "650", "A2")
        printed(backend)
        assert backend.pay.state["done"] and OPEN_DRAWER not in paper[0]


def type_text(window, text):
    for c in text:
        QTest.keyClick(window, c)
        QTest.qWait(60)  # a person, not a scanner
    QTest.keyClick(window, Qt.Key_Return)
    QTest.qWait(30)


def test_two_cards_by_keyboard(tmp_path, paper):
    """An order of 1,500: the first card pays 1,000 and the second 500."""
    with shop(tmp_path) as (backend, window, messages):
        backend.data.show("items", "")
        backend.data.save("", {"item_code": "SET", "name": "Set", "item_group": "Mugs", "rate": "1500", "uom": "Nos"})
        backend.addItem("SET")
        backend.pay.start()
        press(window, "Card")
        press(window, "1"), press(window, "0"), press(window, "0"), press(window, "0")
        press(window, "Take card")  # moves on to the approval code
        type_text(window, "A1")
        assert backend.pay.state["due"] == "500.00" and not backend.pay.state["done"]
        type_text(window, "500")
        type_text(window, "B2")
        assert backend.pay.state["done"] and messages == []
        assert [(p["mode"], p["amount"], p["reference"]) for p in backend.pay.done["payments"]] == [
            ("Card", "1000.00", "A1"), ("Card", "500.00", "B2"),
        ]


def test_two_cards_on_the_terminal(tmp_path, paper):
    with shop(tmp_path, terminal="simulator") as (backend, _, _messages):
        backend.addItem("MUG-WHT")
        backend.pay.start()
        charge(backend, "200")
        charge(backend, "125")
        assert backend.pay.state["done"] and len(backend.pay.done["payments"]) == 2


def test_gift_certificate_and_mobile_payment(tmp_path, paper):
    with shop(tmp_path) as (backend, window, _):
        backend.addItem("MUG-WHT")
        backend.pay.start()
        assert backend.pay.take("Gift certificate", "100", "") == "Enter the certificate number."
        assert backend.pay.take("Gift certificate", "100", "gc-1") == ""
        assert "already used" in backend.pay.take("Gift certificate", "100", "GC-1")
        assert backend.pay.take("Mobile payment", "25", "9001") == "" and backend.pay.state["due"] == "200.00"
        press(window, "Gift certificate")
        press(window, "5"), press(window, "0"), press(window, "0")
        press(window, "Take gift certificate")
        type_text(window, "GC-2")
        assert not backend.pay.state["done"]  # asks first: 300 of it would be lost
        press(window, "Use it")
        s = backend.pay.state
        assert s["done"] and s["unused"] == "300.00" and not s["hasChange"]
        printed(backend)
        assert OPEN_DRAWER not in paper[0]
        backend.pay.leave()
        backend.addItem("MUG-WHT")
        backend.pay.start()
        assert backend.pay.take("Gift certificate", "500", "gc-2") == "Certificate gc-2 was already used on REG1-000001."


def test_free_sale(tmp_path, paper):
    with shop(tmp_path) as (backend, window, _):
        backend.data.show("items", "")
        backend.data.save("", {"item_code": "FREE", "name": "Free", "item_group": "Mugs", "rate": "0", "uom": "Nos"})
        backend.addItem("FREE")
        backend.pay.start()
        press(window, "Finish sale")
        assert backend.pay.state["done"]


def test_terminal(tmp_path, paper, monkeypatch):
    with shop(tmp_path, terminal="simulator") as (backend, window, messages):
        backend.addItem("MUG-WHT")
        backend.pay.start()
        charge(backend, "10.01")
        assert backend.pay.state["payments"] == [] and "declined" in messages[-1][1]
        charge(backend, "10.02")
        [row] = backend.pay.state["payments"]
        assert row["status"] == "unknown" and backend.pay.state["due"] == "314.98"
        backend.pay.take("Cash", "314.98", "")
        assert not backend.pay.state["done"]  # not until the unanswered one is settled
        press(window, "Approved")
        assert backend.pay.confirm(row["id"], " ") != "" and backend.pay.confirm(row["id"], "777") == ""
        assert backend.pay.state["done"]
        assert [p["reference"] for p in backend.pay.done["payments"]] == ["777", ""]
        backend.pay.leave()

        def broken(self, amount, reference):
            raise OSError("cable")

        monkeypatch.setattr(Simulator, "charge", broken)
        backend.addItem("MUG-WHT")
        backend.pay.start()
        charge(backend, "325")
        assert backend.pay.state["payments"][0]["status"] == "unknown"
        monkeypatch.setattr(Simulator, "charge", lambda self, a, r: Result("approved", "OK1"))
        press(window, "Not charged"), press(window, "Not charged")
        assert backend.pay.state["payments"] == []
        charge(backend, "325")
        assert backend.pay.state["done"]


def test_payment_survives_a_crash(tmp_path, paper):
    with shop(tmp_path) as (backend, window, _):
        backend.addItem("MUG-WHT"), backend.addItem("BNS-HSE")
        backend.pay.start()
        backend.pay.take("Card", "100", "A1")
        # Stopped while the terminal was being asked.
        backend.pay.sales.add_payment(backend.pay.order.id, "Card", "Bank", D(50), status="pending")
        code = backend.pay.order.uuid
    with running(tmp_path, demo=True) as (backend, window, _):
        s = backend.pay.state
        assert s["active"] and backend.pay.order.uuid == code and s["due"] == "555.00"
        assert [p["status"] for p in s["payments"]] == ["taken", "unknown"]
        backend.pay.remove(s["payments"][1]["id"])
        backend.pay.take("Cash", "605", "")
        assert backend.pay.state["done"] and backend.cart.lines == []
        assert backend.sales.summary["count"] == 1


def test_unpaid_sale_returns_to_the_cart_after_a_crash(tmp_path, paper):
    with shop(tmp_path) as (backend, _, _messages):
        backend.addItem("MUG-WHT")
        backend.pay.start()
    with running(tmp_path, demo=True) as (backend, _, _messages):
        assert not backend.pay.state["active"] and [x.item_code for x in backend.cart.lines] == ["MUG-WHT"]
        backend.pay.start()
        backend.pay.take("Cash", "325", "")
        assert backend.pay.state["done"]


def test_failed_receipt_keeps_the_sale(tmp_path, monkeypatch):
    with shop(tmp_path) as (backend, _, messages):
        def fail(*_):
            raise sales_module.PrinterError("No paper.")

        monkeypatch.setattr(sales_module, "send", fail)
        backend.addItem("MUG-WHT")
        backend.pay.start()
        backend.pay.take("Cash", "325", "")
        printed(backend)
        assert messages[-1][:2] == ("bad", "REG1-000001 is saved, but the receipt printer didn't work. No paper.")
        assert backend.sales.summary["count"] == 1


def test_hospitality_payment_prints_in_the_kitchen(tmp_path, paper, monkeypatch):
    tickets, broken = [], [True]

    def kitchen(kind, target, data):
        if broken[0]:
            raise floor_module.PrinterError("Off.")
        tickets.append(data)

    monkeypatch.setattr(floor_module, "send", kitchen)
    with shop(tmp_path, industry="hospitality", kitchen_kind="network", kitchen_target="k") as (backend, window, messages):
        rec = backend.records
        area = rec.save("areas", None, {"name": "Main"})
        table = rec.save("tables", None, {"name": "T1", "area_id": area, "seats": 2})
        ben = rec.save("servers", None, {"name": "Ben"})
        backend.records_changed()
        backend.floor.openTable(table)
        backend.addItem("CUP-ESP")
        backend.pay.start()
        assert not backend.pay.state["active"] and messages[-1][1] == "Choose a server first."
        backend.floor.setServer(ben)
        backend.pay.start()
        backend.pay.take("Card", "80", "A1")
        backend.pay.take("Cash", "400", "")
        settle(backend)
        assert backend.pay.state["done"] and "Print it from Orders" in messages[-1][1]
        assert not backend.floor.current["active"] and not backend.floor.tables[0]["open"]
        press(window, "Next sale")
        press(window, "Orders")
        press(window, "REG1-000001")
        broken[0] = False
        press(window, "Print kitchen ticket")
        settle(backend)
        assert len(tickets) == 1 and b"Table T1" in tickets[0] and b"1 x Espresso cup" in tickets[0]
        assert not find(window.contentItem(), text="Print kitchen ticket")
        press(window, "Print receipt again")
        printed(backend)
        assert b"COPY" in paper[-1] and b"Server Ben" in paper[-1]


def test_orders_screen(tmp_path, paper):
    with shop(tmp_path) as (backend, window, messages):
        for mode, ref in (("Cash", ""), ("Card", "A1")):
            backend.addItem("MUG-WHT")
            backend.pay.start()
            backend.pay.take(mode, "325", ref)
            backend.pay.leave()
        press(window, "Orders")
        assert backend.sales.summary["count"] == 2
        press(window, "REG1-000002")
        assert not find(window.contentItem(), text="Print kitchen ticket")
        press(window, "Payment")
        press(window, "Card")
        assert [r["receipt"] for r in backend.sales.rows] == ["REG1-000002"]
        press(window, "Yesterday")
        assert backend.sales.rows == []
        assert backend.sales.setDates("2026-13-01", "") and backend.sales.setDates("2026-02-01", "2026-01-01")
        press(window, "All")
        backend.sales.setFilter("mode", "")
        target = tmp_path / "out.json"
        backend.sales.saveJson(QUrl.fromLocalFile(str(target)))
        assert json.loads(target.read_text("utf-8"))["count"] == 2 and messages[-1][0] == "good"
        backend.sales.saveJson(QUrl.fromLocalFile(str(tmp_path / "missing" / "x.json")))
        assert messages[-1][0] == "bad"
        assert not find(window.contentItem(), text="Send to ERPNext")
        backend.useERPNext(True)
        QTest.qWait(50)
        press(window, "Send to ERPNext")
        press(window, "Send")
        assert "never contacts" in messages[-1][1]


def test_pin(tmp_path, paper):
    register(tmp_path)
    db = Database(tmp_path / "pos.db")
    Records(db.conn).save("cashiers", None, {"name": "Zoe", "pin": "2468"})
    db.close()
    with running(tmp_path, demo=True, select=False) as (backend, window, _):
        press(window, "Front")
        press(window, "Zoe")
        QTest.qWait(250)
        for c in "1111":
            QTest.keyClick(window, c)
        press(window, "OK")
        assert not backend.setup["signedIn"] and find(window.contentItem(), text="That PIN isn't right.")
        press(window, "Back")
        assert find(window.contentItem(), text="Who is selling?")
        press(window, "Zoe")
        for c in "2468":
            press(window, c)
        press(window, "OK")
        assert backend.setup["signedIn"] and backend.settings.cashier == "Zoe"
        assert window.findChild(QObject, "payDialog")


def test_choose_a_found_printer(tmp_path, monkeypatch):
    found = [{"kind": "system", "target": "Front_POS", "name": "Front POS", "note": "USB", "office": False},
             {"kind": "system", "target": "HP", "name": "HP Ink", "note": "", "office": True}]
    monkeypatch.setattr(backend_module, "find_printers", lambda: found)
    sent = []
    monkeypatch.setattr(sales_module, "send", lambda kind, target, data: sent.append((kind, target)))
    register(tmp_path, receipt_kind="system", receipt_target="Old")
    with running(tmp_path, demo=True) as (backend, window, messages):
        press(window, "Setup")
        QTest.qWait(100)
        reveal(window, find(window.contentItem(), text="Receipt printer and cash drawer"))
        assert find(window.contentItem(), text="Not found")  # the one set before is gone
        press(window, "Front POS")
        assert (backend.settings.receipt_kind, backend.settings.receipt_target) == ("system", "Front_POS")
        assert not find(window.contentItem(), text="Not found")
        press(window, "Print test")
        printed(backend)
        assert sent == [("system", "Front_POS")] and messages[-1][0] == "good"
        press(window, "HP Ink")
        assert backend.settings.receipt_width == 0 and not find(window.contentItem(), text="A cash drawer is plugged into this printer")
        backend.setOption("drawer", True)
        press(window, "Print test")
        backend.addItem("MUG-WHT")
        backend.pay.start()
        backend.pay.take("Cash", "325", "")
        printed(backend)
        assert sent[1:] == [("system", "HP")] * 2 and all(k == "good" for k, *_ in messages)
        backend.pay.leave()
        press(window, "Network printer by address")
        type_text(window, "10.0.0.5")
        assert (backend.settings.receipt_kind, backend.settings.receipt_target) == ("network", "10.0.0.5")

        def broken():
            raise RuntimeError("spooler")

        monkeypatch.setattr(backend_module, "find_printers", broken)
        press(window, "Look again")
        QTest.qWait(100)
        assert not backend.findingPrinters and "Couldn't list" in messages[-1][1]
        press(window, "No printer")
        assert backend.settings.receipt_kind == ""


def test_customer_screen(tmp_path, paper):
    with shop(tmp_path, shop_name="Bean There", shop_symbol="₱") as (backend, window, _):
        customer = window.findChild(QObject, "customerScreen")
        shown = lambda text: bool(find(customer.contentItem(), text=text))  # noqa: E731
        assert not customer.isVisible()
        press(window, "Setup")
        reveal(window, find(window.contentItem(), text="Customer screen"))
        press(window, "In a window")
        assert customer.isVisible() and shown("Bean There") and shown("Welcome")
        press(window, "Sale")
        scan(window, "4800000000001")  # the register still has the keyboard
        scan(window, "4800000000004")
        assert shown("Stoneware mug, white") and shown("House blend beans 250 g") and shown("₱705.00")
        QTest.keyClick(window, Qt.Key_F12)  # and its shortcuts
        QTest.qWait(50)
        assert backend.pay.state["active"]
        backend.pay.take("Card", "205", "SECRET1")
        assert shown("Left to pay") and shown("₱500.00") and not shown("SECRET1")
        backend.pay.take("Cash", "600", "")
        assert shown("Thank you!") and shown("₱100.00") and not shown("House blend beans 250 g")
        backend.pay.leave()
        assert shown("Welcome")
        for _ in range(3):
            backend.toggleDark()
        QTest.qWait(500)
        assert customer.grabWindow().pixelColor(5, 5) == window.grabWindow().pixelColor(5, 400)
        customer.close()
        QTest.qWait(30)
        assert backend.settings.customer_screen == "" and not customer.isVisible() and window.isVisible()


def picture(path, color, size=(600, 700)):
    image = QImage(*size, QImage.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return QUrl.fromLocalFile(str(path))


def test_promo_on_the_customer_screen(tmp_path, paper):
    red, blue = picture(tmp_path / "red.png", "#ff0000"), picture(tmp_path / "blue.png", "#0000ff", (1200, 300))
    with shop(tmp_path, shop_symbol="₱", customer_screen="window") as (backend, window, messages):
        customer = window.findChild(QObject, "customerScreen")
        board, totals, lines = (customer.findChild(QObject, n) for n in ("customerPromo", "customerTotals", "customerLines"))
        spot = lambda item: item.mapToScene(QPointF(0, 0))  # noqa: E731
        middle = lambda: customer.grabWindow().pixelColor(  # noqa: E731
            int(spot(board).x() + board.width() / 2), int(spot(board).y() + board.height() / 2)).name()
        scan(window, "4800000000001")
        press(window, "Setup")
        toggle = window.findChild(QObject, "promoToggle")
        reveal(window, toggle)
        press(window, "Show an advertisement or promo")
        assert backend.settings.promo and not board.isVisible()  # there is no picture yet
        assert spot(totals).x() > spot(lines).x()
        assert window.findChild(QObject, "promoSize").property("text") == "Best picture size: 1114 × 1080 pixels"

        backend.addPromo(QUrl.fromLocalFile(str(tmp_path / "pos.db")))
        assert "isn't a picture" in messages[-1][1] and backend.promos == []
        backend.addPromo(red)
        backend.addPromo(blue)
        QTest.qWait(800)
        assert board.isVisible() and middle() == "#ff0000"
        assert spot(totals).y() + totals.height() <= spot(lines).y()  # the total is above the items
        assert lines.height() > 50 and spot(lines).x() + lines.width() <= spot(board).x()
        board.setProperty("at", 1)
        QTest.qWait(800)
        assert middle() == "#0000ff"
        shot = customer.grabWindow()  # a wide picture is shown whole: to both sides, with space above
        left, right, half = int(spot(board).x()) + 3, shot.width() - 3, shot.height() // 2
        assert {shot.pixelColor(x, half).name() for x in (left, right)} == {"#0000ff"}
        assert shot.pixelColor((left + right) // 2, 2).name() != "#0000ff"

        customer.resize(600, 1024)
        QTest.qWait(50)
        assert spot(lines).y() + lines.height() <= spot(board).y() and lines.height() > 50

        kept = Settings.registers(backend.db.conn)[0]
        assert kept.promo and len(kept.promo_images) == 2
        gone = QUrl(backend.promos[1]["url"]).toLocalFile()
        backend.removePromo(backend.promos[1]["id"])
        QTest.qWait(800)
        assert middle() == "#ff0000" and not Path(gone).exists() and (tmp_path / "blue.png").exists()
        backend.setOption("promo", False)
        QTest.qWait(50)
        assert not board.isVisible() and len(backend.promos) == 1  # kept for next time


TWO_SCREENS = """
import sys
sys.path[:0] = ["src", "tests"]
from pathlib import Path
from PySide6.QtCore import QObject, QTimer
from PySide6.QtTest import QTest
from test_ui import register, running
folder = Path(sys.argv[1])
register(folder, cashier="Ana", customer_screen="Second")
with running(folder, demo=True) as (backend, window, _):
    c = window.findChild(QObject, "customerScreen")
    assert c.isVisible() and c.screen().name() == "Second", c.screen().name()
    assert (c.width(), c.height()) == (1024, 600) and c.x() == 1920
    def choose(name):
        backend.setOption("customer_screen", name)
        QTest.qWait(50)
    choose("First")  # the register is there: must not cover it
    assert not c.isVisible()
    choose("Gone")
    assert not c.isVisible()
    choose("Second")
    assert c.isVisible() and c.screen().name() == "Second" and c.x() == 1920
    # Closing the register ends the app, although the other window was open.
    from PySide6.QtGui import QGuiApplication
    QTimer.singleShot(100, window.close)
    QTimer.singleShot(5000, lambda: QGuiApplication.exit(9))
    assert QGuiApplication.exec() == 0
print("fine")
"""


def test_customer_screen_on_a_second_display(tmp_path):
    screens = [
        {"name": n, "x": x, "y": 0, "width": w, "height": h, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}
        for n, x, w, h in (("First", 0, 1920, 1080), ("Second", 1920, 1024, 600))
    ]
    (tmp_path / "screens.json").write_text(json.dumps({"screens": screens}))
    done = subprocess.run(
        [sys.executable, "-c", TWO_SCREENS, str(tmp_path)], capture_output=True, text=True, timeout=60,
        cwd=Path(__file__).parents[1], env={**os.environ, "QT_QPA_PLATFORM": f"offscreen:configfile={tmp_path}/screens.json"},
    )
    assert done.stdout.strip() == "fine", done.stderr
