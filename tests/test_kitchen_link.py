"""Orders on their way to barista_app, with a stand-in for the site."""

import json

import httpx
import pytest
from PySide6.QtCore import QObject
from PySide6.QtTest import QTest

from barista_pos.config import Settings
from barista_pos.erpnext.client import ERPNextClient
from barista_pos.ui import floor as floor_module
from barista_pos.ui import kitchen as kitchen_module
from barista_pos.ui import sales as sales_module
from test_hospitality_ui import press, reveal
from test_ui import register, running


class Site:
    def __init__(self):
        self.online, self.lose_reply, self.refuse = True, False, ""
        self.apps, self.profiles = {"barista_app": {}}, ["Main"]
        self.got: dict[str, dict] = {}

    def __call__(self, request):
        if not self.online:
            raise httpx.ConnectError("offline")
        method = request.url.path.rsplit(".", 1)[-1]
        if method == "get_versions":
            answer = self.apps
        elif method == "info":
            answer = {"api_version": 1, "version": "0.0.1", "pos_profiles": self.profiles}
        else:
            requests = json.loads(request.content)["requests"]
            self.got.update({r["id"]: r for r in requests})
            answer = {"api_version": 1, "results": [
                {"id": r["id"], "ok": not self.refuse, "reason": self.refuse, "number": "" if self.refuse else "042"}
                for r in requests
            ]}
            if self.lose_reply:
                self.lose_reply = False
                raise httpx.ReadTimeout("lost")
        return httpx.Response(200, json={"message": answer})

    @property
    def lines(self):
        return [[(x["name"], x["item_group"], x["qty"]) for x in r["lines"]] for r in self.got.values()]


@pytest.fixture
def linked(tmp_path, monkeypatch):
    site = Site()
    monkeypatch.setattr(kitchen_module, "ERPNextClient", lambda *a: ERPNextClient(*a, httpx.MockTransport(site)))
    monkeypatch.setattr(Settings, "get_secret", lambda self: "s")
    register(tmp_path, cashier="Ana", industry="hospitality", use_erpnext=True, site_url="https://shop.test", api_key="k",
             pos_profile="Main", kitchen_display=True)
    with running(tmp_path, demo=True) as (backend, window, messages):
        area = backend.records.save("areas", None, {"name": "Main", "position": 0})
        backend.records.save("tables", None, {"name": "T1", "area_id": area, "seats": 4})
        backend.records.save("servers", None, {"name": "Ben"})
        backend.records_changed()
        backend.floor.setServer(backend.floor.servers[0]["id"])
        yield backend, window, messages, site


def settle(backend):
    for _ in range(100):
        backend.floor.printers.waitForDone()
        backend.kitchen.pool.waitForDone()
        QTest.qWait(10)
        if not backend.kitchen._sending:
            return


def order(backend, *codes):
    backend.floor.openTable(backend.floor.tables[0]["id"])
    for code in codes:
        backend.addItem(code)
    backend.floor.send()
    settle(backend)


def test_orders_voids_and_the_number(linked, monkeypatch):
    backend, _, messages, site = linked
    receipts = []
    monkeypatch.setattr(sales_module, "send", lambda kind, target, data: receipts.append(data))
    backend.setReceipt("network", "x", 42)
    order(backend, "MUG-WHT", "MUG-WHT")
    assert messages[-1][:2] == ("info", "Table T1 is order 042.") and backend.kitchen.waiting == 0
    order(backend, "BNS-HSE")
    backend.floor.openTable(backend.floor.tables[0]["id"])
    backend.floor.voidLine(0, "1")
    settle(backend)
    mug, beans = ("Stoneware mug, white", "Mugs"), ("House blend beans 250 g", "Beans")
    assert site.lines == [[(*mug, "2")], [(*beans, "1")], [(*mug, "-1")]]
    first, second, void = site.got.values()
    assert first["order_id"] == second["order_id"] and first["lines"][0]["line_id"] == void["lines"][0]["line_id"]
    assert (first["table"], first["server"], first["order_type"], first["pos_profile"]) == ("T1", "Ben", "dine_in", "Main")
    backend.pay.start()
    backend.pay.take("Cash", backend.pay.state["dueText"], "")
    backend.sales.printers.waitForDone()
    assert b"Order 042" in receipts[0] and len(site.got) == 3


def test_nothing_is_lost_or_sent_twice_without_a_connection(linked):
    backend, _, messages, site = linked
    site.online = False
    order(backend, "MUG-WHT")
    order(backend, "BNS-HSE")
    warnings = [m for m in messages if "aren't reaching" in m[1]]
    assert backend.kitchen.waiting == 2 and len(warnings) == 1 and not site.got
    site.online, site.lose_reply = True, True  # it gets there, but the answer doesn't
    backend.kitchen.send_waiting()
    settle(backend)
    ids = list(site.got)
    assert backend.kitchen.waiting == 2 and len(ids) == 2
    backend.kitchen.send_waiting()
    settle(backend)
    assert backend.kitchen.waiting == 0 and list(site.got) == ids  # the same ids again
    assert any("connected again" in m[1] for m in messages)


def test_waiting_orders_survive_a_restart(linked):
    backend, _, _, site = linked
    site.online = False
    order(backend, "MUG-WHT")
    from barista_pos.db import Database

    db = Database(backend.folder / "pos.db")
    assert db.conn.execute("SELECT COUNT(*) FROM kitchen_outbox").fetchone()[0] == 1
    db.close()


def test_failed_paper_does_not_tell_the_display_twice(linked, monkeypatch):
    backend, _, _, site = linked
    backend.setKitchen("network", "x", 42)
    broken = [True]

    def send(*_):
        if broken:
            raise floor_module.PrinterError("No paper.")

    monkeypatch.setattr(floor_module, "send", send)
    order(backend, "MUG-WHT")
    assert not site.got  # still marked as not sent, so it is pressed again
    broken.clear()
    order(backend)
    assert len(site.got) == 1
    broken.append(True)
    backend.floor.openTable(backend.floor.tables[0]["id"])
    backend.floor.cancelOrder()  # can't be pressed again
    settle(backend)
    assert [x[0][2] for x in site.lines] == ["1", "-1"]


def test_a_refused_order_is_said_and_not_repeated(linked):
    backend, _, messages, site = linked
    site.refuse = "This user can't send orders for the POS Profile Main."
    order(backend, "MUG-WHT")
    assert messages[-1][0] == "bad" and "Tell the kitchen" in messages[-1][1] and backend.kitchen.waiting == 0


def test_connection_test_in_setup(linked):
    backend, window, messages, site = linked
    press(window, "Setup")
    reveal(window, window.findChild(QObject, "displayToggle"))

    def answer():
        press(window, "Test connection")
        settle(backend)
        QTest.qWait(50)
        return messages[-1][:2]

    assert answer() == ("good", "Connected to barista_app 0.0.1. Orders can be sent.")
    site.profiles = []
    assert answer()[0] == "bad" and "POS Profile Main" in messages[-1][1]
    site.apps = {}
    assert "isn't installed" in answer()[1]
    site.online = False
    assert "Can't reach" in answer()[1]


def test_off_sends_nothing(linked):
    backend, _, _, site = linked
    backend.setOption("kitchen_display", False)
    order(backend, "MUG-WHT")
    assert not site.got and backend.kitchen.waiting == 0
