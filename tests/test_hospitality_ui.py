"""Hospitality and hand-kept data, driven through the real window."""

import pytest
from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPointF, Qt
from PySide6.QtTest import QTest

from barista_pos.hardware.printer import PrinterError
from barista_pos.ui import floor as floor_module
from test_ui import click, register, running, scan


def find(item, **props):
    """First visible item whose properties match."""
    if item.isVisible() and all(item.property(k) == v for k, v in props.items()):
        return item
    for child in item.childItems():
        if found := find(child, **props):
            return found


def press(window, text):
    """Click the button with this text, wherever it is on screen, dialogs included."""
    QTest.qWait(250)
    buttons = [i for i in walk(window.contentItem()) if i.property("text") == text and i.isEnabled()]
    assert buttons, f"no button {text!r}"
    click(window, buttons[-1])  # dialogs come last
    QTest.qWait(30)


def reveal(window, item):
    """Scroll Setup until the item is near the top."""
    page = window.findChild(QObject, "setupScreen")
    page.setProperty("contentY", page.property("contentY") + item.mapToItem(page, QPointF(0, 0)).y() - 150)
    QTest.qWait(50)


def lines(backend):
    return [(x.name, x.qty, x.sent_qty) for x in backend.cart.lines]


@pytest.fixture
def cafe(tmp_path, monkeypatch):
    """Two tables, one server, a network kitchen printer whose tickets land in a list."""
    register(tmp_path, cashier="Ana", industry="hospitality", kitchen_kind="network", kitchen_target="kitchen")
    tickets = []
    monkeypatch.setattr(floor_module, "send", lambda kind, target, data: tickets.append(data))
    with running(tmp_path, demo=True) as (backend, window, messages):
        save = backend.records.save
        area = save("areas", None, {"name": "Main"})
        for name in ("T10", "T2"):
            save("tables", None, {"name": name, "area_id": area, "seats": 4})
        save("servers", None, {"name": "Ben"})
        backend.records_changed()
        yield backend, window, messages, tickets, tmp_path


def settle(backend):
    backend.floor.printers.waitForDone()
    QTest.qWait(30)


def test_dine_in_from_table_to_kitchen(cafe):
    backend, window, messages, tickets, _ = cafe
    floor = backend.floor
    assert [t["name"] for t in floor.tables] == ["T2", "T10"]
    scan(window, "4800000000001")  # no order open: ignored
    assert backend.cart.lines == []

    press(window, "T2")
    assert floor.current["table"] == "T2" and floor.store.count_open() == 0
    scan(window, "4800000000001")
    assert floor.store.count_open() == 1
    press(window, "Send order")
    assert messages[-1][:2] == ("bad", "Choose a server first.")
    press(window, "Choose server")
    press(window, "Ben")
    press(window, "Send order")
    settle(backend)
    assert not floor.current["active"] and len(tickets) == 1
    assert b"Table T2" in tickets[0] and b"1 x Stoneware mug" in tickets[0]
    assert [(t["name"], t["open"]) for t in floor.tables] == [("T2", True), ("T10", False)]

    press(window, "T2")
    backend.addItem("MUG-WHT")
    backend.addItem("BNS-HSE")
    press(window, "Send order")
    settle(backend)
    assert b"1 x Stoneware mug" in tickets[1] and b"1 x House blend" in tickets[1]

    press(window, "T2")
    assert backend.settings.last_server and lines(backend)[0][1:] == (2, 2)
    click(window, find(window.contentItem(), text="−"))  # the mug, the first line
    assert lines(backend)[0][1] == 2  # asks first
    press(window, "Void")
    settle(backend)
    assert lines(backend)[0][1:] == (1, 1) and b"VOID 1 x Stoneware" in tickets[2]


def test_move_to_go_and_cancel(cafe):
    backend, window, messages, tickets, _ = cafe
    floor = backend.floor
    floor.setServer(floor.servers[0]["id"])
    press(window, "New To Go")
    backend.addItem("MUG-WHT")
    floor.setCustomer("Marco")
    floor.send()
    settle(backend)
    assert b"To Go: Marco" in tickets[0]
    floor.openTable(floor.tables[0]["id"])
    backend.addItem("BNS-HSE")
    floor.leave()

    press(window, "Marco")
    press(window, "Dine in")
    assert floor.freeTables[0]["name"] == "T10" and len(floor.freeTables) == 1
    floor.moveTo(floor.tables[0]["id"])
    assert "already has" in messages[-1][1] and not floor.current["dineIn"]
    press(window, "T10")
    assert floor.current["table"] == "T10" and floor.toGo == []

    for problem in (lambda: backend.setIndustry("retail"), lambda: setattr(backend, "demo", False) or backend.getItems()):
        problem()
        assert messages[-1][:2] == ("bad", "Close the 2 open orders first.")
    assert backend.hospitality and "Close the 2" in backend.setShop("", "")
    assert "Close the 2" in backend.addTax("VAT", "5", True)

    press(window, "Cancel order")
    assert floor.current["active"]  # asks first
    QTest.qWait(250)
    click(window, [i for i in walk(window.contentItem()) if i.property("text") == "Cancel order"][-1])
    settle(backend)
    assert floor.store.count_open() == 1 and b"VOID 1 x Stoneware" in tickets[-1]


def walk(item):
    if item.isVisible():
        yield item
        for child in item.childItems():
            yield from walk(child)


def test_printer_failure_then_restart(cafe, monkeypatch):
    backend, window, messages, tickets, folder = cafe
    floor = backend.floor
    floor.setServer(floor.servers[0]["id"])

    def broken(*_):
        raise PrinterError("It's off.")

    working = floor_module.send
    monkeypatch.setattr(floor_module, "send", broken)
    floor.openTable(floor.tables[0]["id"])
    backend.addItem("MUG-WHT")
    floor.send()
    settle(backend)
    assert messages[-1][:2] == ("bad", "Table T2 is saved, but the kitchen ticket didn't print. It's off.")
    assert floor.tables[0]["unsent"]
    monkeypatch.setattr(floor_module, "send", working)

    from barista_pos.core.orders import OrderStore
    from barista_pos.db import Database

    other = Database(folder / "pos.db")  # what a restart would read
    [(order, saved)] = OrderStore(other.conn).open_orders()
    other.close()
    assert [(x.name, x.qty, x.sent_qty) for x in saved] == [("Stoneware mug, white", 1, 0)]
    floor.openOrder(order.id)
    floor.send()
    settle(backend)
    assert len(tickets) == 1 and not floor.tables[0]["unsent"]


def test_no_lowering_while_ticket_prints(cafe, monkeypatch):
    import threading

    backend, window, messages, _, _ = cafe
    floor = backend.floor
    floor.setServer(floor.servers[0]["id"])
    release = threading.Event()
    monkeypatch.setattr(floor_module, "send", lambda *_: release.wait(5))
    floor.openTable(floor.tables[0]["id"])
    backend.addItem("MUG-WHT")
    order_id = floor.order.id
    floor.send()
    floor.openOrder(order_id)
    backend.stepQty(0, -1)
    floor.cancelOrder()
    assert "still printing" in messages[-1][1] and lines(backend)[0][1] == 1
    backend.addItem("MUG-WHT")
    release.set()
    settle(backend)
    assert lines(backend)[0][1:] == (2, 1)


def type_into(window, label_text, text):
    screen = window.findChild(QObject, "dataScreen")
    entry = next(
        i for i in walk(screen)
        if isinstance(i.property("modelData"), dict) and i.property("modelData").get("label") == label_text
        and i.metaObject().indexOfProperty("editable") >= 0
    )
    field = next(i for i in walk(entry) if i.metaObject().indexOfProperty("placeholderText") >= 0)
    click(window, field)
    for c in text:
        QTest.keyClick(window, c)


def test_start_from_nothing(tmp_path):
    """No ERPNext, no data: everything is typed in by hand, then sold."""
    with running(tmp_path, demo=False, select=False) as (backend, window, messages):
        QTest.qWait(250)
        assert not backend.settings.registered and not find(window.contentItem(), text="Setup")
        assert find(window.contentItem(), text="No registers yet")
        press(window, "Create register")  # opens the form
        press(window, "Create register")
        assert find(window.contentItem(), text="Enter the register name.")
        name = find(window.contentItem(), placeholderText="Front counter")
        click(window, name)
        for c in "till":
            QTest.keyClick(window, c)
        press(window, "Create register")
        assert backend.settings.registered and backend.settings.register_name == "till"
        QTest.qWait(250)
        for c in "Mia":
            QTest.keyClick(window, c)
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(250)
        assert backend.settings.cashier == "Mia" and backend.cashiers == ["Mia"]
        assert backend.setShop("Corner", "$") == ""
        assert backend.totals["taxes"] == [] == backend.setup["taxes"]
        window.setProperty("screen", "setup")
        QTest.qWait(50)
        for args, problem in ((("", "10"), "name"), (("GST", "x"), "number"), (("GST", ""), "above 0"), (("GST", "101"), "up to 100")):
            assert problem in backend.addTax(*args, False)
        assert backend.addTax("Levy", "2", True) == ""
        reveal(window, find(window.contentItem(), placeholderText="VAT"))
        for hint, text in (("VAT", "GST"), ("12", "10")):
            click(window, find(window.contentItem(), placeholderText=hint))
            for c in text:
                QTest.keyClick(window, c)
        press(window, "Added to prices")
        press(window, "Add tax")
        assert "already" in backend.addTax("gst", "5", True)
        assert backend.removeTax(0) == ""
        assert find(window.contentItem(), text="GST 10%") and not find(window.contentItem(), text="Levy 2%")
        window.setProperty("screen", "home")
        QTest.qWait(50)

        press(window, "Add items")
        press(window, "Groups")
        press(window, "Add group")
        type_into(window, "Name", "drinks")
        press(window, "Save")
        press(window, "Items")
        press(window, "Add item")
        press(window, "Save")
        screen = window.findChild(QObject, "dataScreen")
        assert screen.property("problem") == "Enter the code."
        for label, text in (("Code", "tea"), ("Name", "tea"), ("Price", "4.50"), ("Barcode", "12345")):
            type_into(window, label, text)
        press(window, "Choose")
        press(window, "drinks")
        press(window, "Save")
        assert screen.property("problem") == "" and not screen.property("editing")
        assert backend.data.rows[0]["source"] == "Local"

        press(window, "Sale")
        scan(window, "12345")
        assert backend.totals["payable"] == "$4.95"

        # Renaming the cashier in use follows them; deactivating asks for another.
        backend.data.show("cashiers", "")
        me = backend.data.rows[0]["id"]
        assert backend.data.save(me, {"name": "Mia R"}) == "" and backend.settings.cashier == "Mia R"
        assert backend.data.setActive(me, False) == "" and backend.settings.cashier == ""
        QTest.qWait(250)
        assert find(window.contentItem(), text="Who is selling?")

    # The next start: choose the register, then the cashier.
    with running(tmp_path, demo=False, select=False) as (backend, window, messages):
        assert find(window.contentItem(), text="Choose a register") and not backend.settings.registered
        press(window, "till")
        s = backend.settings
        assert (s.register, s.register_name, s.shop_name) == ("REG1", "till", "Corner")
        assert s.shop_taxes == [{"name": "GST", "rate": "10", "inclusive": False}]
        backend.addCashier("Zoe"), backend.leaveRegister()

        press(window, "Create another register")
        code = find(window.contentItem(), text="REG2")
        assert code
        assert "already uses the code" in backend.createRegister("Bar", "reg1", "retail", "", "")
        press(window, "Back")
        press(window, "till")
        QTest.keyClick(window, Qt.Key_Escape)
        assert find(window.contentItem(), text="Who is selling?")  # can't be skipped
        press(window, "Zoe")
        QTest.qWait(250)
        assert backend.setup["signedIn"] and not find(window.contentItem(), text="Who is selling?")

        assert backend.createRegister("Bar", "BAR", "hospitality", "", "") == ""
        assert [r["name"] for r in backend.registers] == ["Bar", "till"] and backend.hospitality
        assert backend.setRegister("Bar", "REG1") and backend.settings.register == "BAR"
        backend.selectRegister(1)
        assert not backend.hospitality and backend.settings.shop_name == "Corner"


def test_every_form_opens(cafe):
    backend, window, *_ = cafe
    window.setProperty("screen", "data")
    screen = window.findChild(QObject, "dataScreen")
    for kind in ("items", "groups", "cashiers", "servers", "areas", "tables"):
        QMetaObject.invokeMethod(screen, "show", Q_ARG("QVariant", kind))
        QMetaObject.invokeMethod(screen, "edit", Q_ARG("QVariant", backend.data.rows[0]["id"]))
        QTest.qWait(30)
        assert screen.property("editing") and backend.data.rows
    window.setProperty("screen", "setup")
    QTest.qWait(50)
