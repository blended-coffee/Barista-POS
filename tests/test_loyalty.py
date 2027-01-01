"""Loyalty cards: the shop's own, and those of ERPNext's customers."""

import json
from decimal import Decimal as D

import httpx
import pytest
from PySide6.QtCore import QObject, Qt
from PySide6.QtTest import QTest

from barista_pos.config import Settings
from barista_pos.core.loyalty import LoyaltyStore, balance, for_sale, usable, worth
from barista_pos.core.records import RecordError
from barista_pos.core.sales import SalesStore
from barista_pos.erpnext.client import ERPNextClient
from barista_pos.erpnext.push import invoice, problem
from barista_pos.hardware.tickets import receipt
from barista_pos.ui import loyalty as loyalty_module
from test_hospitality_ui import cafe, press  # noqa: F401
from test_sales import PROFILE
from test_ui import register, running, scan

MUG = "MUG-WHT"  # 325.00 in the demo


def test_points_and_money():
    assert worth(3, D("0.335")) == D("1.00")  # never more than the points are worth
    assert usable(500, D(1), D("325.50")) == 325 and usable(10, D(1), D(325)) == 10
    assert usable(500, D("0.25"), D("10.10")) == 40
    assert usable(5, D(0), D(10)) == usable(5, D(1), D(0)) == usable(-5, D(1), D(9)) == usable(1, D("0.001"), D(9)) == 0


# The shop's own cards


@pytest.fixture
def own(tmp_path):
    register(tmp_path, cashier="Ana", loyalty=True)
    with running(tmp_path, demo=True) as (backend, window, messages):
        backend.records.save("cards", None, {"name": "90001234", "holder": "Maria"})
        yield backend, window, messages


def give(backend, points, card=1):
    with backend.db.conn as conn:
        conn.execute("INSERT INTO loyalty_entries (card_id, points, created_at) VALUES (?, ?, '')", (card, points))


def points(backend, card=1):
    return balance(backend.db.conn, card)


def card_state(backend):
    return backend.pay.state["loyalty"]


def test_earn_then_pay_with_points(own):
    backend, window, messages = own
    backend.addItem(MUG)
    backend.pay.start()
    scan(window, "90001234")
    assert card_state(backend)["title"] == "Maria" and card_state(backend)["canUse"] == 0
    assert "Loyalty points" not in [m["mode"] for m in backend.pay.modes]
    press(window, "Take cash")
    assert backend.pay.state["loyaltyNote"] == "Earned 3 points. The card now has 3." and points(backend) == 3
    press(window, "Next sale")

    give(backend, 97)
    backend.addItem(MUG)
    backend.pay.start()
    assert not card_state(backend)["has"]  # a new customer
    scan(window, "90001234")
    press(window, "Loyalty points")
    dialog = window.findChild(QObject, "payDialog")
    press(window, "Use points")
    assert backend.pay.state["due"] == "225.00" and dialog.property("mode") == "Cash"
    assert backend.loyalty.remove() == backend.loyalty.accept("x") == "Remove the payment with points first."
    press(window, "Take cash")
    sale = backend.pay.done
    assert sale["loyalty"]["used"] == 100 and sale["loyalty"]["earned"] == 2 and points(backend) == 2  # only on the money
    paper = receipt(sale, "Shop")
    assert b"ending 1234" in paper and b"90001234" not in paper and b"Points now" in paper
    assert messages == []


def test_points_can_pay_for_everything(own):
    backend, window, _ = own
    give(backend, 400)
    backend.addItem(MUG)
    backend.pay.start()
    backend.loyalty.accept("90001234")
    assert card_state(backend)["canUse"] == 325
    for wrong in ("", "0", "1.5", "-3", "x", "²", "326"):
        assert backend.pay.redeem(wrong)
    assert backend.pay.redeem("325") == "" and backend.pay.state["done"]
    assert points(backend) == 75 and backend.sales.store.summary({})["modes"] == {"Loyalty points": D("325.00")}


def test_card_survives_back_but_not_the_next_customer(own):
    backend, window, _ = own
    backend.addItem(MUG)
    backend.pay.start()
    backend.loyalty.accept("90001234")
    backend.pay.leave()
    backend.addItem(MUG)
    backend.pay.start()
    assert card_state(backend)["title"] == "Maria"
    backend.pay.leave()
    backend.setQty(0, "0")  # emptied without pressing Clear
    backend.addItem(MUG)
    backend.pay.start()
    assert not card_state(backend)["has"]


def test_register_while_paying(own):
    backend, window, messages = own
    backend.addItem(MUG)
    backend.pay.start()
    scan(window, "55500001")
    press(window, "Register")
    assert card_state(backend)["title"] == "55500001" and messages == []
    press(window, "Remove card")
    assert not card_state(backend)["has"]
    # An item isn't a card, and neither is taken as an amount.
    scan(window, "4800000000001")
    assert messages.pop()[1] == "Finish this payment before scanning." and backend.pay.state["payments"] == []
    backend.records.set_active("cards", 1, False)
    scan(window, "90001234")
    assert "deactivated" in messages.pop()[1]
    window.findChild(QObject, "cardNumber").forceActiveFocus()
    for c in "55500001":
        QTest.keyClick(window, c)
        QTest.qWait(60)
    QTest.keyClick(window, Qt.Key_Return)
    QTest.qWait(30)
    assert card_state(backend)["title"] == "55500001"


def test_two_tables_cannot_use_the_same_points(cafe):  # noqa: F811
    backend, window, _, _, _ = cafe
    backend.setOption("loyalty", True)
    backend.records.save("cards", None, {"name": "90001234"})
    give(backend, 100)
    first, second = backend.floor.tables
    backend.floor.setServer(backend.floor.servers[0]["id"])
    for table, expected in ((first, 100), (second, 0)):
        backend.pay.order = backend.pay.cart = None  # as on another register that shares this database
        backend.floor.openTable(table["id"])
        backend.addItem(MUG)
        backend.pay.start()
        backend.loyalty.accept("90001234")
        assert card_state(backend)["canUse"] == expected
        if expected:
            assert backend.pay.redeem("100") == ""
    # The points vanish before the payment is finished: nothing is booked.
    with backend.db.conn as conn:
        conn.execute("UPDATE payments SET points = 101")
    backend.pay.leave()
    backend.floor.openTable(first["id"])
    backend.pay.take("Cash", "225", "")
    assert not backend.pay.state["done"] and points(backend) == 100


def test_cards_in_data(own):
    backend, _, _ = own
    rec = backend.records
    give(backend, 5)
    assert [(r["name"], r["note"]) for r in rec.rows("cards", "mari")] == [("90001234", "5 points, Maria")]
    with pytest.raises(RecordError, match="already"):
        rec.save("cards", None, {"name": "90001234"})
    with pytest.raises(RecordError, match="has been used"):
        rec.delete("cards", 1)
    rec.save("cards", 1, {"name": "777", "holder": "Maria"})  # a lost card: the points move to the new one
    assert LoyaltyStore(backend.db.conn).find("777")["id"] == 1 and points(backend) == 5


def test_rules(own):
    backend, _, _ = own
    save = backend.loyalty.setRules
    for wrong in (("", "1"), ("x", "1"), ("0", "1"), ("100", "0"), ("NaN", "1"), ("10", "11")):
        assert save(*wrong)
    assert save("50", "0.5") == "" and backend.loyalty.rules == {"spend": "50", "value": "0.5"}


def test_off_by_default(tmp_path):
    register(tmp_path, cashier="Ana")
    with running(tmp_path, demo=True) as (backend, window, messages):
        backend.addItem(MUG)
        backend.pay.start()
        assert not card_state(backend)["shown"]
        scan(window, "90001234")
        assert messages.pop()[1] == "Finish this payment before scanning."
        backend.pay.take("Cash", "325", "")
        assert backend.pay.done["loyalty"] is None


# ERPNext's


class Site:
    def __init__(self):
        self.online, self.points, self.refuse, self.note, self.old = True, 120, "", "", False

    def __call__(self, request):
        if not self.online:
            raise httpx.ConnectError("offline")
        if self.old:
            text = "Failed to get method for command barista_app.api.pos.loyalty_card"
            return httpx.Response(417, json={"_server_messages": json.dumps([json.dumps({"message": text})])})
        assert request.url.params["pos_profile"] == "Main"
        answer = {"ok": False, "reason": self.refuse} if self.refuse else {
            "ok": True, "reason": "", "customer": "CUST-1", "customer_name": "Maria", "loyalty_program": "Club",
            "points": self.points, "point_value": "0.5", "note": self.note,
        }
        return httpx.Response(200, json={"message": {"api_version": 1, **answer}})


@pytest.fixture
def linked(tmp_path, monkeypatch):
    site = Site()
    monkeypatch.setattr(loyalty_module, "ERPNextClient", lambda *a: ERPNextClient(*a, httpx.MockTransport(site)))
    monkeypatch.setattr(Settings, "get_secret", lambda self: "s")
    register(tmp_path, cashier="Ana", loyalty=True, use_erpnext=True, site_url="https://shop.test", api_key="k", pos_profile="Main")
    with running(tmp_path, demo=True) as (backend, window, messages):
        backend.demo = False  # only its items are wanted
        backend.db.set_meta("profile", PROFILE)
        backend.reload_catalog()
        yield backend, window, messages, site


def wait(backend):
    for _ in range(200):
        backend.loyalty.pool.waitForDone()
        QTest.qWait(10)
        if not backend.loyalty._asking:
            return


def start(backend, card="90001234"):
    backend.addItem(MUG)
    backend.pay.start()
    assert backend.loyalty.accept(card) == ""
    wait(backend)


def test_erpnext_points_become_a_redemption(linked):
    backend, window, messages, site = linked
    start(backend)
    assert (card_state(backend)["title"], card_state(backend)["canUse"]) == ("Maria", 120)
    press(window, "Loyalty points")
    press(window, "Use points")
    assert backend.pay.state["due"] == "₱265.00"
    press(window, "Take cash")
    sale = backend.pay.done
    assert backend.pay.state["loyaltyNote"].startswith("ERPNext adds")
    doc = invoice(sale, PROFILE)
    assert (doc["customer"], doc["loyalty_program"], doc["redeem_loyalty_points"]) == ("CUST-1", "Club", 1)
    assert (doc["loyalty_points"], doc["loyalty_amount"]) == (120, 60.0)
    assert [(p["mode_of_payment"], p["amount"]) for p in doc["payments"]] == [("Cash", 265.0)]
    assert problem(sale, PROFILE, {MUG}, {"Cash"}) == ""
    backend.pay.leave()

    # ERPNext still says 120, but those are in a sale it doesn't have yet.
    start(backend)
    assert card_state(backend)["canUse"] == 0
    backend.pay.leave(), backend.clearCart()
    SalesStore(backend.db.conn).sent(1, "SINV-1")  # from now on barista_app subtracts them
    site.points = 800
    start(backend)
    assert backend.pay.redeem("650") == "" and backend.pay.state["done"]
    doc = invoice(backend.pay.done, PROFILE)
    assert [(p["mode_of_payment"], p["amount"]) for p in doc["payments"]] == [(backend.payment_modes()[0]["mode"], 0)]
    assert messages == []


def test_erpnext_offline(linked):
    backend, _, messages, site = linked
    site.online = False
    start(backend)
    assert not card_state(backend)["has"] and "new on this computer" in messages.pop()[1]
    site.online = True
    backend.loyalty.accept("90001234"), wait(backend)
    backend.pay.leave()
    site.online = False
    backend.pay.start(), wait(backend)  # asked again, as the points may have changed
    assert card_state(backend)["points"] == "Points unknown offline" and card_state(backend)["canUse"] == 0
    backend.loyalty.remove()
    backend.loyalty.accept("90001234"), wait(backend)
    assert "still earns points" in messages.pop()[1]
    backend.pay.take("Cash", "325", "")
    doc = invoice(backend.pay.done, PROFILE)
    assert doc["customer"] == "CUST-1" and doc["loyalty_program"] == "Club" and "redeem_loyalty_points" not in doc


def test_erpnext_refusals(linked):
    backend, _, messages, site = linked
    site.refuse = "No customer in ERPNext has the loyalty card 90001234."
    start(backend)
    assert messages.pop()[1] == site.refuse and not card_state(backend)["has"]
    site.refuse, site.old = "", True
    backend.loyalty.accept("90001234"), wait(backend)
    assert "latest barista_app" in messages.pop()[1]
    site.old = False
    backend.loyalty.accept("90001234")
    backend.pay.take("Cash", "325", "")  # paid before ERPNext answered
    wait(backend)
    assert "wasn't added" in messages.pop()[1] and backend.pay.done["loyalty"] is None


def test_own_points_cannot_go_to_erpnext():
    card = {"source": "local", "id": 1, "card": "1", "holder": "", "spend": "100", "value": "1"}
    paid = [{"type": "Points", "mode": "Loyalty points", "amount": "5", "points": 5, "reference": "5"}]
    sale = {"lines": [], "erpnext": None, "taxes": [], "payments": paid, "loyalty": for_sale(card, paid, D(5), "Cash")}
    assert "own loyalty points" in problem(sale, PROFILE, set(), set())
    assert problem({**sale, "payments": [], "loyalty": for_sale(card, [], D(5), "Cash")}, PROFILE, set(), set()) == ""
