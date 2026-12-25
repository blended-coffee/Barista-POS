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

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    db = Database(folder / "pos.db")
    Settings(register_name="Front counter", cashier="Ana", shop_symbol="₱").create(db.conn)
    db.close()
    app, backend, engine = build(folder, demo=True)
    window = engine.rootObjects()[0]
    backend.selectRegister(1)
    backend.setCashier("Ana")
    QMetaObject.invokeMethod(window.findChild(QObject, "cashierDialog"), "close")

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

    for code in ("MUG-WHT", "BNS-HSE", "MUG-WHT", "EQP-FLT"):
        backend.addItem(code)
    both("retail-sale")
    backend.clearCart()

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
    screen("setup")
    both("setup")
    close(app, backend, engine)

with tempfile.TemporaryDirectory() as tmp:
    app, backend, engine = build(Path(tmp))
    window = engine.rootObjects()[0]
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
    window.findChild(QObject, "setupScreen").setProperty("contentY", 520)
    shot("taxes-none")
    backend.addTax("VAT", "12", True)
    backend.addTax("Service", "5", False)
    shot("taxes-added")
    close(app, backend, engine)
