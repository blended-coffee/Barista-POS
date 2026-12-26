"""Drives the real window with an offscreen display."""

import os
import threading
from contextlib import contextmanager
from decimal import Decimal as D

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, Qt, qInstallMessageHandler
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from barista_pos import __version__
from barista_pos.app import build, close
from barista_pos.config import Settings
from barista_pos.db import Database
from barista_pos.ui import backend as backend_module
from test_erpnext import fake_site, lists


def register(folder, **setup):
    db = Database(folder / "pos.db")
    Settings(register_name="Front", **setup).create(db.conn)
    db.set_meta("seen_version", __version__)  # or the news of an update would be in the way
    db.close()


@contextmanager
def running(folder, demo, select=True):
    warnings = []
    qInstallMessageHandler(lambda kind, ctx, text: warnings.append(text) if ".qml" in text else None)
    app, backend, engine = build(folder, demo)
    window = engine.rootObjects()[0]
    if len(backend.registers) == 1 and select:
        backend.selectRegister(backend.registers[0]["id"])
        backend.setCashier("Ana")
        QMetaObject.invokeMethod(window.findChild(QObject, "cashierDialog"), "close")
        QTest.qWait(250)
    messages = []
    backend.message.connect(lambda kind, text: messages.append((kind, text, threading.current_thread())))
    window.requestActivate()
    QTest.qWait(50)
    yield backend, window, messages
    close(app, backend, engine)
    qInstallMessageHandler(None)
    assert warnings == []


@pytest.fixture
def ui(tmp_path):
    register(tmp_path, cashier="Ana")
    with running(tmp_path, demo=True) as parts:
        yield parts


def fields(item):
    if item.metaObject().indexOfProperty("placeholderText") >= 0 and item.isVisible():
        yield item
    for child in item.childItems():
        yield from fields(child)


def click(window, item):
    at = item.mapToScene(QPoint(int(item.width() / 2), int(item.height() / 2)))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, at.toPoint())


def scan(window, code):
    for c in code:
        QTest.keyClick(window, c)
    QTest.keyClick(window, Qt.Key_Return)
    QTest.qWait(20)


def test_scan_without_focus(ui):
    backend, window, _ = ui
    scan(window, "4800000000001")
    assert [(x.item_code, x.qty) for x in backend.cart.lines] == [("MUG-WHT", 1)]


def test_scan_in_search_keeps_typed_text(ui):
    backend, window, messages = ui
    QTest.keyClick(window, Qt.Key_F2)
    search = window.activeFocusItem()
    assert isinstance(search, QQuickItem) and search.property("placeholderText")
    search.setProperty("text", "mug")
    scan(window, "4800000000004")
    assert search.property("text") == "mug"
    scan(window, "9999999999999")
    assert messages[-1][:2] == ("bad", "No item has the code 9999999999999.")
    assert [x.item_code for x in backend.cart.lines] == ["BNS-HSE"]


def test_scan_in_quantity_box_does_not_change_quantity(ui):
    backend, window, messages = ui
    backend.addItem("MUG-WHT")
    QTest.qWait(200)
    box = next(f for f in fields(window.contentItem()) if f.property("text") == "1")
    click(window, box)
    assert box.hasActiveFocus()
    scan(window, "4800000000004")
    assert [(x.item_code, x.qty) for x in backend.cart.lines] == [("MUG-WHT", 1), ("BNS-HSE", 1)]
    assert messages == []


def test_edit_quantity(ui):
    backend, window, _ = ui
    backend.addItem("MUG-WHT")
    QTest.qWait(200)
    box = next(f for f in fields(window.contentItem()) if f.property("text") == "1")
    click(window, box)
    QTest.keyClick(window, "5")
    QTest.qWait(80)  # a person's pause before Enter
    QTest.keyClick(window, Qt.Key_Return)
    assert backend.cart.lines[0].qty == 5


def wait_idle(backend):
    for _ in range(100):
        QTest.qWait(20)
        if not backend.busy:
            return
    raise AssertionError("still busy")


def test_get_items(ui, monkeypatch):
    backend, _, messages = ui
    backend.demo = False
    backend.getItems()
    assert "Connect to ERPNext" in messages.pop()[1]
    backend.useERPNext(True)
    backend.settings.pos_profile = "Main"
    monkeypatch.setattr(Settings, "get_secret", lambda self: "s")
    monkeypatch.setattr(backend_module, "ERPNextClient", lambda *a: fake_site(lists()))
    backend.getItems()
    wait_idle(backend)
    assert messages == [("good", "3 items ready to sell.", threading.main_thread())]
    assert backend.groups == ["Mugs"]

    monkeypatch.setattr(backend_module, "ERPNextClient", lambda *a: fake_site(lists(), denied={"Item"}))
    backend.getItems()
    wait_idle(backend)
    assert messages[-1][:2] == ("bad", "No access") or "access" in messages[-1][1]
    assert backend.db.count_items() == 3

    backend.addItem("MUG")
    backend.getItems()
    assert "current sale" in messages[-1][1]


def test_use_erpnext_or_not(tmp_path, monkeypatch):
    from test_hospitality_ui import find

    monkeypatch.setattr(Settings, "get_secret", lambda self: "s")
    monkeypatch.setattr(backend_module, "ERPNextClient", lambda *a: fake_site(lists()))
    register(tmp_path, cashier="Ana", shop_taxes=[{"name": "Local tax", "rate": "1", "inclusive": True}])
    with running(tmp_path, demo=False) as (backend, window, messages):
        modes = lambda: [m["mode"] for m in backend.pay.modes]  # noqa: E731
        taxes = lambda: [t["label"] for t in backend.setup["taxes"]]  # noqa: E731
        shown = lambda text: bool(find(window.contentItem(), text=text))  # noqa: E731
        own = ["Cash", "Card", "Mobile payment", "Gift certificate"]
        backend.records.save("modes", None, {"name": "Maya", "type": "General"})
        assert modes() == [*own, "Maya"] and taxes() == ["Local tax 1%"] and not shown("Sync ERPNext")

        window.setProperty("screen", "setup")
        QTest.qWait(200)
        page, toggle = (window.findChild(QObject, n) for n in ("setupScreen", "erpnextToggle"))
        assert not shown("Connect")

        def flip():
            page.setProperty("contentY", toggle.mapToItem(page, QPointF(0, 0)).y() + page.property("contentY") - 200)
            QTest.qWait(150)
            click(window, toggle)
            QTest.qWait(100)

        flip()
        assert toggle.property("checked") and shown("Connect") and shown("Sync ERPNext")
        assert modes() == [*own, "Maya"]  # nothing was downloaded yet
        backend.settings.pos_profile = "Main"
        backend.getItems()
        wait_idle(backend)
        assert modes() == ["Cash", "Card"] and taxes() != ["Local tax 1%"] and backend.setup["fromERPNext"]

        backend.addItem("MUG")
        flip()  # not during a sale: the switch goes back
        assert "current sale" in messages[-1][1] and toggle.property("checked") and backend.settings.use_erpnext
        backend.clearCart()
        flip()
        assert not toggle.property("checked") and not shown("Sync ERPNext")
        assert modes() == [*own, "Maya"] and taxes() == ["Local tax 1%"]
        assert backend.money(D(1), True) == "₱1.00"  # kept from the profile
        assert backend.profile.get("name") is None and backend.db.item("MUG")
        flip()
        assert modes() == ["Cash", "Card"]  # without syncing again


def test_connected_before_it_was_a_choice(tmp_path):
    db = Database(tmp_path / "pos.db")
    for code, setup in (("A1", '{"site_url": "https://x.test"}'), ("B1", "{}"), ("C1", '{"site_url": "https://x.test", "use_erpnext": false}')):
        db.conn.execute("INSERT INTO registers (code, name, setup, created_at) VALUES (?, ?, ?, '')", (code, code, setup))
    assert [r.use_erpnext for r in Settings.registers(db.conn)] == [True, False, False]
    db.close()


def test_light_and_dark(tmp_path):
    register(tmp_path, cashier="Ana")
    pixel = lambda w: w.grabWindow().pixelColor(5, 400).lightness()  # noqa: E731
    with running(tmp_path, demo=True) as (backend, window, _):
        assert backend.appearance == "system"
        backend.setAppearance("light")
        QTest.qWait(400)
        assert pixel(window) > 200
        backend.toggleDark()
        curtain = window.findChild(QObject, "curtain")
        seen = set()
        for _ in range(40):
            QTest.qWait(15)
            seen.add(pixel(window) // 20)
        assert len(seen) > 4  # passed through the shades in between
        assert pixel(window) < 40 and not curtain.isVisible()
        for _ in range(5):  # impatient tapping ends where the setting says
            backend.toggleDark()
        QTest.qWait(500)
        assert not backend.dark and pixel(window) > 200
        backend.toggleDark()
    # Dark from the very first screen, before a register is chosen.
    with running(tmp_path, demo=True, select=False) as (backend, window, _):
        assert backend.dark and pixel(window) < 40


def test_register_that_was_dark_stays_dark(tmp_path):
    register(tmp_path, dark=True)
    with running(tmp_path, demo=True) as (backend, _, _messages):
        assert backend.dark and backend.appearance == "dark"


def test_demo_starts_at_the_register_list(tmp_path):
    with running(tmp_path, demo=True, select=False) as (backend, _, _messages):
        assert not backend.settings.registered
        assert [r["name"] for r in backend.registers] == ["Demo register"]
        assert backend.setup["taxes"] == []
