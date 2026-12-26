"""Render the demo to PNG files: python tests/screenshots.py OUTPUT_FOLDER"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Q_ARG, QMetaObject, QObject  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from barista_pos.app import build, close  # noqa: E402
from barista_pos.config import Settings  # noqa: E402
from barista_pos.db import Database  # noqa: E402
from barista_pos.hardware.terminal import Simulator  # noqa: E402
from barista_pos.ui import backend as backend_module  # noqa: E402

backend_module.find_printers = lambda: [
    {"kind": "system", "target": "Counter", "name": "EPSON TM-T82", "note": "USB", "office": False},
    {"kind": "system", "target": "Kitchen", "name": "Kitchen XP-80", "note": "Network", "office": False},
    {"kind": "system", "target": "Office", "name": "Office inkjet", "note": "Network", "office": True},
]
backend_module.SerialScanner.ports = staticmethod(lambda: ["COM3"])

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    db = Database(folder / "pos.db")
    Settings(register_name="Front counter", cashier="Ana", shop_symbol="₱", use_erpnext=True).create(db.conn)
    db.close()
    app, backend, engine = build(folder, demo=True)
    window = engine.rootObjects()[0]
    backend.setAppearance("light")
    backend.selectRegister(1)
    backend.setCashier("Ana")
    QMetaObject.invokeMethod(window.findChild(QObject, "cashierDialog"), "close")
    news = window.findChild(QObject, "whatsNew")

    def shot(name):
        QTest.qWait(500)
        window.grabWindow().save(str(out / f"{name}.png"))

    def screen(name):
        window.setProperty("screen", name)

    def both(name):
        """Light and dark, then light at the smallest window size."""
        shot(f"{name}-light")
        backend.toggleDark()
        shot(f"{name}-dark")
        backend.toggleDark()
        window.resize(1280, 720)
        shot(f"{name}-small")
        window.resize(1366, 820)

    shot("whats-new")  # as after an update from 0.1.0
    QMetaObject.invokeMethod(news, "close")
    QTest.qWait(300)
    backend.setShop("Demo Shop", "₱")
    for code in ("MUG-WHT", "BNS-HSE", "MUG-WHT", "EQP-FLT"):
        backend.addItem(code)
    both("retail-sale")
    backend.toggleDark()
    QTest.qWait(150)
    window.grabWindow().save(str(out / "switching.png"))
    QTest.qWait(400)
    backend.toggleDark()
    QTest.qWait(400)
    Simulator.delay = 0
    customer = window.findChild(QObject, "customerScreen")
    backend.setOption("customer_screen", "window")
    QTest.qWait(100)
    window.resize(1366, 820)

    def second(name, size=(1280, 720)):
        customer.resize(*size)
        QTest.qWait(400)
        customer.grabWindow().save(str(out / f"{name}.png"))

    second("customer-sale")
    second("customer-portrait", (600, 1024))
    backend.pay.start()
    both("pay")
    backend.pay.take("Cash", "1000", "")
    shot("pay-split")
    second("customer-paying")
    window.findChild(QObject, "payDialog").setProperty("mode", "Card")
    shot("pay-card")
    window.findChild(QObject, "payDialog").setProperty("mode", "Gift certificate")
    shot("pay-gift")
    window.findChild(QObject, "payDialog").setProperty("mode", "Cash")
    backend.setOption("terminal", "simulator")
    backend.pay.charge("Card", "100.02")
    backend.pay.terminals.waitForDone()
    shot("pay-unknown")
    backend.pay.confirm(backend.pay.state["payments"][1]["id"], "482913")
    backend.pay.take("Cash", "200", "")
    both("paid")
    second("customer-paid")
    second("customer-tiny", (800, 480))
    backend.setOption("customer_screen", "")
    backend.pay.leave()
    for codes, mode in ((("CUP-ESP",), "Cash"), (("EQP-KTL", "BNS-DRK"), "Card"), (("GFT-TOT",), "Cash")):
        for code in codes:
            backend.addItem(code)
        backend.pay.start()
        backend.pay.take(mode, backend.pay.state["dueText"], "" if mode == "Cash" else "731204")
        backend.pay.leave()
    backend.sales.store.sent(2, "ACC-SINV-2026-00041")
    backend.sales.store.not_sent([3], "Gooseneck kettle 1 L isn't in ERPNext. Add it there, then press Sync ERPNext.")
    window.findChild(QObject, "toast").setProperty("opacity", 0)
    screen("orders")
    QTest.qWait(50)
    window.findChild(QObject, "ordersScreen").setProperty("openId", 3)
    both("orders")
    screen("home")

    editor = backend.data
    editor.show("items", "")
    editor.save("", {"item_code": "LATTE", "name": "Latte", "item_group": "Gifts", "rate": "180", "uom": "Nos"})
    backend.setIndustry("hospitality")
    floor = backend.floor
    floor.openTable(floor.tables[3]["id"])
    floor.setServer(floor.servers[2]["id"])
    backend.addItem("LATTE")
    floor.leave()
    both("tables")
    floor.openTable(floor.tables[1]["id"])
    backend.addItem("CUP-ESP")
    backend.addItem("LATTE")
    both("order")
    backend.stepQty(1, -1)
    shot("order-void")
    floor.leave()
    QTest.qWait(300)
    screen("data")
    QTest.qWait(50)
    QMetaObject.invokeMethod(window.findChild(QObject, "dataScreen"), "edit", Q_ARG("QVariant", "LATTE"))
    both("data")
    QMetaObject.invokeMethod(window.findChild(QObject, "dataScreen"), "show", Q_ARG("QVariant", "modes"))
    QMetaObject.invokeMethod(window.findChild(QObject, "dataScreen"), "edit", Q_ARG("QVariant", "4"))
    shot("data-payments")
    screen("setup")
    both("setup")
    backend.setReceipt("system", "Counter", 42)
    window.findChild(QObject, "setupScreen").setProperty("contentY", 590)
    shot("setup-hardware")
    backend.setReceipt("system", "Office", 0)
    shot("setup-office")
    from barista_pos.hardware import pages, tickets

    (out / "receipt.pdf").write_bytes(pages.pdf(tickets.receipt(backend.sales.store.get(1), "Demo Shop", "Thank you!", tickets.OFFICE)))
    close(app, backend, engine)

with tempfile.TemporaryDirectory() as tmp:
    app, backend, engine = build(Path(tmp))
    window = engine.rootObjects()[0]
    backend.setAppearance("light")
    shot("register-none")
    window.findChild(QObject, "registerScreen").setProperty("creating", True)
    both("register-create")
    backend.createRegister("Front counter", "REG1", "retail", "", "")
    backend.createRegister("Coffee bar", "BAR", "hospitality", "", "")
    for name in ("Ana", "Ben"):
        backend.addCashier(name)
    backend.leaveRegister()
    QMetaObject.invokeMethod(window.findChild(QObject, "cashierDialog"), "close")
    both("register-choose")
    backend.selectRegister(1)
    shot("cashier-choose")
    backend.setCashier("Ana")
    QMetaObject.invokeMethod(window.findChild(QObject, "cashierDialog"), "close")
    window.setProperty("screen", "setup")
    window.findChild(QObject, "setupScreen").setProperty("contentY", 1230)
    shot("taxes-none")
    backend.addTax("VAT", "12", True)
    backend.addTax("Service", "5", False)
    shot("taxes-added")
    close(app, backend, engine)
