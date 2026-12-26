"""Payments, finished sales, receipts and sending to ERPNext, without a window."""

import json
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx
import pytest

from barista_pos.config import Settings
from barista_pos.core.cart import Cart
from barista_pos.core.orders import RETAIL, Order, OrderError, OrderStore
from barista_pos.core.records import RecordError, Records
from barista_pos.core.sales import SalesStore, build_sale, export, quick_cash
from barista_pos.db import Database
from barista_pos.erpnext import push
from barista_pos.erpnext.client import ERPNextClient, ERPNextError, PermissionDenied, Unanswered
from barista_pos.erpnext.pull import rules_from_profile
from barista_pos.erpnext.push import invoice, remarks, send_sales
from barista_pos.hardware.scanner import CodeSplitter
from barista_pos.hardware.tickets import OPEN_DRAWER, receipt

PROFILE = {
    "name": "Main", "company": "Shop", "customer": "Walk-in", "price_list": "Retail", "currency": "PHP", "symbol": "₱",
    "warehouse": "Stores - S", "update_stock": 1, "taxes_and_charges": "", "taxes": [], "round_total": False,
    "smallest_fraction": "0", "erpnext_major": 16, "downloaded_at": "2026-01-01T00:00:00",
}
MUG = {"item_code": "MUG", "name": "Mug", "uom": "Nos", "rate": D("125.50"), "tax_rates": {}, "tracked": False}


NONE = dict.fromkeys(("sent", "held", "refused", "different", "submitted", "drafts", "gone"), 0)


@pytest.fixture
def shop(tmp_path):
    db = Database(tmp_path / "pos.db")
    register = Settings(register="REG1", register_name="Front")
    register.create(db.conn)
    yield db, SalesStore(db.conn), register
    db.close()


def sell(shop, qty=2, pay=(("Cash", "Cash", None),), profile=PROFILE, order=None, **names):
    db, store, register = shop
    cart = Cart(rules_from_profile(profile))
    cart.add(MUG)
    cart.set_qty(0, qty)
    order = order or Order(RETAIL, register_id=register.id)
    OrderStore(db.conn).save(order, cart)
    left = cart.totals().payable
    for mode, kind, amount in pay:
        amount = D(amount) if amount else left
        store.add_payment(order.id, mode, kind, min(amount, left), amount, "" if kind == "Cash" else "A1")
        left -= min(amount, left)
    names = {"register": "REG1", "register_name": "Front", "cashier": "Ana", "table": "", "server": "", **names}
    return store.complete(order.id, register.id, build_sale(order, cart, store.payments(order.id), names, profile))


def test_quick_cash():
    assert quick_cash(D("251.00")) == [D("251.00"), D(300), D(500), D(1000)]
    assert quick_cash(D(1000)) == [D(1000)]


def test_split_payment_and_change(shop):
    sale = sell(shop, pay=(("Card", "Bank", "100"), ("Cash", "Cash", "200")))
    assert (sale["receipt_no"], sale["total"], sale["change"]) == ("REG1-000001", "251.00", "49.00")
    assert [(p["mode"], p["amount"], p["tendered"]) for p in sale["payments"]] == [
        ("Card", "100", "100"), ("Cash", "151.00", "200"),
    ]
    assert sell(shop)["receipt_no"] == "REG1-000002"


def test_unpaid_order_cannot_be_completed(shop):
    db, store, register = shop
    for amount, status, text in (("100", "taken", "add up"), ("251.00", "unknown", "still open")):
        cart = Cart()
        cart.add(MUG), cart.set_qty(0, 2)
        order = Order(RETAIL, register_id=register.id)
        OrderStore(db.conn).save(order, cart)
        store.add_payment(order.id, "Card", "Bank", D(amount), status=status)
        names = {"register": "REG1"}
        with pytest.raises(OrderError, match=text):
            store.complete(order.id, register.id, build_sale(order, cart, store.payments(order.id), names, PROFILE))
    # A failed attempt uses up no receipt number.
    assert sell(shop)["receipt_no"] == "REG1-000001"


def test_receipt_numbers_survive_a_reused_code(shop):
    db, store, register = shop
    sell(shop), sell(shop)
    register.register = "OLD"
    register.save(db.conn)
    other = Settings(register="REG1", register_name="New")
    other.create(db.conn)
    assert sell((db, store, other))["receipt_no"] == "REG1-000003"


def test_find_and_export(shop):
    db, store, _ = shop
    sell(shop), sell(shop, pay=(("Card", "Bank", None),), cashier="Ben")
    db.conn.execute("UPDATE orders SET closed_at = ? WHERE id = 1", ((datetime.now(timezone.utc) - timedelta(days=3)).isoformat(timespec="seconds"),))
    today = date.today()
    count = lambda **f: store.summary(f)["count"]  # noqa: E731
    assert count() == 2 and count(**{"from": today}) == 1 == count(to=today - timedelta(days=1))
    assert count(cashier="Ben") == count(mode="Card") == count(text="000002") == 1 and count(sent="yes") == 0
    assert store.summary({})["modes"] == {"Cash": D("251.00"), "Card": D("251.00")}
    assert store.values("cashier") == ["Ana", "Ben"]
    out = json.loads(json.dumps(export(store.find({}), {"cashier": ""})))
    assert (out["count"], out["total"]) == (2, "502.00") and out["filters"] == {}
    assert [s["receipt_no"] for s in out["sales"]] == ["REG1-000001", "REG1-000002"]
    assert "id" not in out["sales"][0]


@pytest.mark.parametrize("width", [32, 42])
def test_receipt_fits_the_paper(shop, width):
    profile = {**PROFILE, "taxes": [{"charge_type": "On Net Total", "account_head": "V", "rate": "12", "amount": "0", "description": "VAT 12%", "row_id": 0, "inclusive": True}]}
    data = receipt(sell(shop, pay=(("Cash", "Cash", "500"),), profile=profile), "Shop", "Thanks", width, copy=True)
    for text in (b"REG1-000001", b"COPY", b"2 x 125.50", b"VAT 12%, included", b"Change", b"249.00", b"Thanks"):
        assert text in data
    assert OPEN_DRAWER not in data
    for line in data.split(b"\n"):
        shown = line.rsplit(b"\x1bE", 1)[-1][1:] if b"\x1bE" in line else line
        assert len(shown) <= width


def test_code_splitter():
    s = CodeSplitter()
    assert s.feed(b"480") == [] and s.feed(b"01\r\n\r\n99\r") == ["48001", "99"] and s.feed(b"x\n") == ["x"]


def test_pins(shop):
    rec = Records(shop[0].conn)
    ana = rec.save("cashiers", None, {"name": "Ana", "pin": "1234"})
    assert rec.has_pin("Ana") and rec.pin_matches("Ana", "1234") and not rec.pin_matches("Ana", "1235")
    assert rec.get("cashiers", ana)["pin"] == "****"
    rec.save("cashiers", ana, {"name": "Ana B", "pin": "****"})
    assert rec.pin_matches("Ana B", "1234") and not rec.pin_matches("Ana B", "")
    for bad in ("12", "abcd", "123456789"):
        with pytest.raises(RecordError, match="4 to 8 digits"):
            rec.save("cashiers", ana, {"name": "Ana", "pin": bad})
    rec.save("cashiers", ana, {"name": "Ana", "pin": ""})
    assert not rec.has_pin("Ana")


# Sending


class Site:
    """Enough of ERPNext to receive invoices: all or nothing, totals added up from the lines."""

    def __init__(self):
        self.invoices, self.batches, self.submitted = [], [], []
        self.refuse = lambda doc: False
        self.after_insert = lambda: None
        self.extra, self.short = 0, False
        self.saved, self.locked = [], False
        self.walk_in = None  # barista_app isn't installed

    def client(self):
        return ERPNextClient("https://shop.test", "k", "s", httpx.MockTransport(self.handle))

    def handle(self, request):
        method = request.url.path.rsplit(".", 1)[-1]
        reply = lambda message: httpx.Response(200, json={"message": message})  # noqa: E731
        if method == "get_versions":
            return reply({"erpnext": {}} if self.walk_in is None else {"erpnext": {}, "barista_app": {}})
        if method == "info":
            return reply({"api_version": 1, "pos_profiles": ["Main"], "walk_in_customer": self.walk_in})
        if method == "insert_many":
            assert request.method == "POST"
            docs = json.loads(request.content)["docs"]
            self.batches.append(len(docs))
            if any(self.refuse(d) for d in docs):
                return httpx.Response(417, json={"_server_messages": json.dumps([json.dumps({"message": "Stock is short"})])})
            names = []
            for d in docs:
                names.append(f"SINV-{len(self.invoices) + 1}")
                total = sum(i["qty"] * i["rate"] for i in d["items"]) + self.extra
                self.invoices.append({**d, "name": names[-1], "docstatus": 0, "grand_total": total, "rounded_total": 0})
            self.after_insert()
            return reply(names)
        if method.endswith("submit_cancel_or_update_docs"):
            self.submitted += json.loads(request.content)["docnames"]
            return reply(self.submitted[:1])
        if method == "submit_invoice":
            doc = next(d for d in self.invoices if d["name"] == json.loads(request.content)["name"])
            if self.short:
                return httpx.Response(417, json={"_server_messages": json.dumps([json.dumps({"message": "<b>1</b> Mug needed"})])})
            doc["docstatus"] = 1
            self.submitted.append(doc["name"])
            return reply({"api_version": 1, "name": doc["name"], "submitted": True})
        if method == "get":
            return reply(next(d for d in self.invoices if d["name"] == request.url.params["name"]))
        if method == "save":
            if self.locked:
                return httpx.Response(417, json={"_server_messages": json.dumps([json.dumps({"message": "Changed by Jo"})])})
            doc = json.loads(request.content)["doc"]
            self.saved.append(doc["name"])
            next(d for d in self.invoices if d["name"] == doc["name"]).update(doc)
            return reply(doc)
        filters = {f[0]: f for f in json.loads(request.url.params["filters"])}
        rows = self.invoices
        if "name" in filters:
            rows = [r for r in rows if r["name"] in filters["name"][2]]
        else:
            rows = [r for r in rows if r["remarks"].startswith(filters["remarks"][2].rstrip("%"))]
        start = int(request.url.params["limit_start"])
        return reply(rows[start : start + 500])


def push_all(shop, site, items=("MUG",), modes=("Cash", "Card"), profile=PROFILE, **kw):
    store = shop[1]
    with site.client() as client:
        return send_sales(client, store, store.find({"sent": "no"})[::-1], profile, set(items), set(modes), **kw)


def test_invoice_fields(shop):
    db = shop[0]
    rec = Records(db.conn)
    area = rec.save("areas", None, {"name": "Main"})
    table = rec.save("tables", None, {"name": "T2", "area_id": area, "seats": 4})
    order = Order("dine_in", table, rec.save("servers", None, {"name": "Ben"}), customer_name="Jo | x")
    sale = sell(shop, pay=(("Card", "Bank", "51"), ("Cash", "Cash", "500")), order=order, table="T2", server="Ben")
    assert remarks(sale) == f"REG1-000001 | Dine in | Table T2 | Server Ben | Jo / x | Cashier Ana | Card A1 | ref {order.uuid[:12]}"
    doc = invoice(sale, PROFILE)
    assert (doc["is_pos"], doc["set_posting_time"], doc["posting_date"]) == (1, 1, date.today().isoformat())
    assert [p["amount"] for p in doc["payments"]] == [51.0, 200.0]  # what was kept, without the change
    assert doc["items"] == [{
        "item_code": "MUG", "qty": 2.0, "uom": "Nos", "rate": 125.5, "price_list_rate": 125.5, "allow_zero_valuation_rate": 1,
    }]
    assert "is_created_using_pos" not in doc


def test_send_once(shop, monkeypatch):
    monkeypatch.setattr(push, "BATCH", 2)
    site = Site()
    for _ in range(5):
        sell(shop)
    assert push_all(shop, site) == {**NONE, "sent": 5, "held": 0, "refused": 0, "different": 0}
    assert site.batches == [2, 2, 1] and site.submitted == []
    assert push_all(shop, site)["sent"] == 0 and len(site.invoices) == 5
    assert [s["erpnext_name"] for s in shop[1].find({})] == [f"SINV-{n}" for n in (5, 4, 3, 2, 1)]


def test_one_bad_sale_does_not_stop_the_rest(shop):
    site = Site()
    for _ in range(3):
        sell(shop)
    site.refuse = lambda d: d["remarks"].startswith("REG1-000002")
    assert push_all(shop, site) == {**NONE, "sent": 2, "held": 0, "refused": 1, "different": 0}
    [left] = shop[1].find({"sent": "no"})
    assert (left["receipt_no"], left["send_note"]) == ("REG1-000002", "Stock is short")
    site.refuse = lambda d: False
    assert push_all(shop, site)["sent"] == 1 and shop[1].find({})[1]["send_note"] == ""


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("x"), httpx.RemoteProtocolError("x")])
def test_lost_answer_never_doubles(shop, failure):
    """ERPNext saved the invoices, but we never heard back."""
    site = Site()
    sell(shop), sell(shop)

    def lose():
        raise failure

    site.after_insert = lose
    with pytest.raises(Unanswered, match="nothing will be doubled"):
        push_all(shop, site)
    assert len(site.invoices) == 2 and shop[1].summary({})["unsent"] == 2
    site.after_insert = lambda: None
    with pytest.raises(ERPNextError, match="5 minutes"):
        push_all(shop, site)
    shop[0].conn.execute("UPDATE orders SET send_started_at = '2026-01-01T00:00:00+00:00'")
    assert push_all(shop, site)["sent"] == 2 and len(site.invoices) == 2


def test_unreachable_site_can_be_retried_at_once(shop):
    sell(shop)

    def down(request):
        raise httpx.ConnectError("refused")

    client = ERPNextClient("https://shop.test", "k", "s", httpx.MockTransport(down))
    with pytest.raises(ERPNextError, match="Can't reach"):
        send_sales(client, shop[1], shop[1].find({}), PROFILE, {"MUG"}, {"Cash"})
    assert push_all(shop, Site())["sent"] == 1


def test_no_permission_keeps_sales_unsent(shop):
    sell(shop), sell(shop)
    site = Site()
    real = site.handle
    site.handle = lambda r: httpx.Response(403, json={}) if r.method == "POST" else real(r)
    with pytest.raises(PermissionDenied):
        push_all(shop, site)
    assert push_all(shop, Site())["sent"] == 2


def test_held_back(shop):
    site = Site()
    sell(shop)
    assert push_all(shop, site, items=())["held"] == 1
    assert "Mug isn't in ERPNext" in shop[1].find({})[0]["send_note"] and site.batches == []
    assert push_all(shop, site)["sent"] == 1
    # Sold before ERPNext was connected.
    own = {**Settings().shop_profile()}
    sell(shop, profile=own)
    taxed = {**PROFILE, "taxes": [{"x": 1}]}
    assert push_all(shop, site, profile=taxed)["held"] == 1
    assert push_all(shop, site, modes=("Card",))["held"] == 1
    assert push_all(shop, site)["sent"] == 1 and site.invoices[-1]["customer"] == "Walk-in"


def test_walk_in_customer(shop):
    """For sales made while the POS Profile had no customer."""
    site, nobody = Site(), {**PROFILE, "customer": ""}
    sell(shop, profile=nobody)
    for site.walk_in in (None, ""):
        assert push_all(shop, site, profile=nobody)["held"] == 1 and site.batches == []
        assert "has no customer" in shop[1].find({})[0]["send_note"]
    site.walk_in = "CUST-1"
    sell(shop)  # this one was sold to the profile's customer, and stays so
    assert push_all(shop, site, profile=nobody)["sent"] == 2
    assert [i["customer"] for i in site.invoices] == ["CUST-1", "Walk-in"]


def test_same_code_on_two_computers(shop):
    site = Site()
    sell(shop)
    push_all(shop, site)
    site.invoices[0]["remarks"] = "REG1-000001 | Cashier Zed | ref ffffffffffff"
    shop[0].conn.execute("UPDATE orders SET erpnext_name = ''")
    assert push_all(shop, site)["refused"] == 1 and len(site.invoices) == 1
    assert "Two computers" in shop[1].find({})[0]["send_note"]


def test_submit_only_matching_totals(shop):
    site = Site()
    sell(shop)
    site.extra = 1
    assert push_all(shop, site, submit=True) == {**NONE, "sent": 1, "different": 1}
    assert site.submitted == [] and "252.00, not 251.00" in shop[1].find({})[0]["send_note"]
    site.extra = 0
    sell(shop), sell(shop)
    assert push_all(shop, site, submit=True)["drafts"] == 1  # the site says the first one failed
    assert site.submitted == ["SINV-2", "SINV-3"]
    assert ["couldn't be submitted" in s["send_note"] for s in shop[1].find({})[:2]] == [False, True]


def test_submitted_by_barista_app(shop):
    site, store = Site(), shop[1]
    site.walk_in, site.short = "", True
    again = lambda: store.find({"sent": "open"})[::-1]  # noqa: E731

    def push(submit=True):
        with site.client() as client:
            return send_sales(client, store, again(), PROFILE, {"MUG"}, {"Cash"}, submit)

    sell(shop)
    assert push(submit=False) == {**NONE, "sent": 1} and store.summary({})["drafts"] == 1
    sell(shop)
    assert push() == {**NONE, "sent": 1, "drafts": 2}
    assert store.find({})[0]["send_note"] == "SINV-2 is still a draft. 1 Mug needed"
    site.short = False
    assert push() == {**NONE, "submitted": 2} and len(site.invoices) == 2
    assert [s["send_note"] for s in store.find({})] == ["", ""] and again() == [] and store.summary({})["drafts"] == 0
    # Dealt with in ERPNext in the meantime: noted once, never sent again.
    for _ in range(3):
        sell(shop)
    push(submit=False)
    site.invoices[2]["docstatus"], site.invoices[3]["docstatus"] = 1, 2
    del site.invoices[4]
    assert push() == {**NONE, "gone": 2} and again() == [] and len(site.submitted) == 2
    assert [s["send_note"][:18] for s in store.find({})[:3]] == ["SINV-5 was removed", "SINV-4 was cancell", ""]


@pytest.mark.parametrize("walk_in", [None, "Walk-in Customer"])  # without and with barista_app
def test_resend_updates_failed_drafts(shop, walk_in):
    site = Site()
    site.walk_in = walk_in
    sell(shop), sell(shop)
    push_all(shop, site)
    old, current = site.invoices
    old["items"][0]["allow_zero_valuation_rate"] = 0  # sent by an earlier version
    old["set_warehouse"] = "Corrected by hand"

    def again():
        with site.client() as client:
            return send_sales(client, shop[1], shop[1].find({})[::-1], PROFILE, {"MUG"}, {"Cash"}, submit=True)

    site.locked = True
    assert again()["drafts"] >= 1 and old["name"] not in site.submitted
    assert "couldn't be updated. Changed by Jo" in shop[1].find({})[-1]["send_note"]
    site.locked = False
    again()
    assert site.saved == [old["name"]] and old["name"] in site.submitted
    assert old["items"][0]["allow_zero_valuation_rate"] == 1 and old["set_warehouse"] == "Corrected by hand"


def test_connection_lost_while_submitting(shop):
    site, store, real = Site(), shop[1], Site.handle
    site.walk_in = ""

    def broken(request):
        if request.url.path.endswith("submit_invoice") and site.submitted:
            raise httpx.ConnectError("no route")
        return real(site, request)

    site.handle = broken
    sell(shop), sell(shop)
    with pytest.raises(ERPNextError, match="still drafts"):
        push_all(shop, site, submit=True)
    assert store.summary({})["drafts"] == 1 and store.summary({})["unsent"] == 0


def test_payment_mode_records(shop):
    db, store, _ = shop
    rec = Records(db.conn)
    sell(shop, pay=(("Mobile payment", "General", None),))
    ids = {r["name"]: r["id"] for r in rec.rows("modes")}
    with pytest.raises(RecordError, match="has been used"):
        rec.delete("modes", ids["Mobile payment"])
    maya = rec.save("modes", None, {"name": "Maya", "type": "General"})
    rec.save("modes", ids["Card"], {"name": "Visa", "type": "Bank"})
    assert [m["mode"] for m in db.payment_modes()] == ["Cash", "Visa", "Mobile payment", "Gift certificate", "Maya"]
    # The POS Profile decides what is offered; nothing entered here is lost.
    modes = [{"mode": "Cash", "type": "Cash", "is_default": 1}, {"mode": "mobile payment", "type": "Phone", "is_default": 0},
             {"mode": "GC", "type": "General", "is_default": 0}, {"mode": "Voucher", "type": "General", "is_default": 0}]
    catalog = {"items": [], "barcodes": [], "payment_modes": modes, "profile": PROFILE}
    db.replace_catalog(catalog)
    kinds = lambda: {m["mode"]: m["type"] for m in db.payment_modes(True)}  # noqa: E731
    assert kinds() == {"Cash": "Cash", "mobile payment": "General", "GC": "Gift", "Voucher": "General"}
    ids = {r["name"]: r["id"] for r in rec.rows("modes")}
    rec.save("modes", ids["Voucher"], {"name": "Voucher", "type": "Gift"})
    db.replace_catalog(catalog)
    assert kinds()["Voucher"] == "Gift"
    with pytest.raises(RecordError, match="from ERPNext"):
        rec.save("modes", ids["Voucher"], {"name": "X", "type": "Gift"})
    # The shop's own are still there for when ERPNext is off, without those only ERPNext has.
    own = lambda: [m["mode"] for m in db.payment_modes()]  # noqa: E731
    assert own() == ["Cash", "Visa", "mobile payment", "Gift certificate", "Maya"]
    with pytest.raises(RecordError, match="already"):
        rec.save("modes", None, {"name": "maya", "type": "General"})
    assert rec.save("modes", None, {"name": "gc", "type": "Gift"}) == ids["GC"] and "GC" in own()
    db.replace_catalog({**catalog, "payment_modes": modes[:1]})
    assert list(kinds()) == ["Cash"] and own()[:2] == ["Cash", "Visa"] and "Maya" in own()
    with pytest.raises(RecordError, match="at least one"):
        rec.set_active("modes", ids["Cash"], False)  # the profile's only one
    db.replace_catalog(catalog)
    for name in ("Cash", "mobile payment", "GC", "Visa", "Gift certificate"):
        rec.set_active("modes", ids[name], False)
    with pytest.raises(RecordError, match="at least one"):
        rec.set_active("modes", maya, False)
    assert list(kinds()) == ["Voucher"] and own() == ["Maya"]


def test_two_cards_and_gift_certificate_reach_erpnext(shop):
    db, store, _ = shop
    sale = sell(shop, qty=12, pay=(("Card", "Bank", "1000"), ("Card", "Bank", "500"), ("Gift certificate", "Gift", "100")))
    assert (sale["total"], sale["change"], sale["unused"]) == ("1506.00", "0.00", "94.00")
    site = Site()
    assert push_all(shop, site)["held"] == 1  # the mode isn't in the profile
    assert push_all(shop, site, modes=("Card", "Gift certificate"))["sent"] == 1
    rows = [(p["mode_of_payment"], p["amount"]) for p in site.invoices[0]["payments"]]
    assert rows == [("Card", 1000.0), ("Card", 500.0), ("Gift certificate", 6.0)]
    assert b"not used" in receipt(sale, "Shop") and b"94.00" in receipt(sale, "Shop")


def test_office_page(shop, monkeypatch, tmp_path):
    from PySide6.QtGui import QGuiApplication

    from barista_pos.hardware import pages, printer
    from barista_pos.hardware.tickets import OFFICE, Page

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    page = receipt(sell(shop), "Shop", "Thanks", OFFICE)
    assert isinstance(page, Page) and any(r.right == "₱251.00" for r in page)
    assert pages.pdf(page).startswith(b"%PDF")
    long = Page(page * 30)
    assert pages.pdf(long).count(b"/Type /Page\n") > 1
    # Goes through the driver: a PDF, never marked raw.
    ran = []

    def run(command, input=None, **_):
        ran.append((command, input))
        return type("Done", (), {"stdout": "PageSize/Media Size: A4 *Letter\n"})

    monkeypatch.setattr(pages.subprocess, "run", run)
    monkeypatch.setattr(pages.sys, "platform", "linux")
    printer.send("system", "HP", page)
    command, data = ran[-1]
    assert command[:3] == ["lp", "-d", "HP"] and "raw" not in command and data.startswith(b"%PDF")
    with pytest.raises(printer.PrinterError, match="installed"):
        printer.send("network", "10.0.0.1", page)


def test_refuses_jobs_that_would_never_print(monkeypatch):
    from datetime import datetime

    from barista_pos.hardware import find_printers as found, printer
    from barista_pos.hardware.tickets import Page

    links = {
        "HP_Smart_Tank": "dnssd://HP%20Smart%20Tank._ipp._tcp.local./?uuid=54630db5",
        "Laser": "ipp://10.0.0.9:631/ipp/print",
        "EPSON_TM-m30": "ipp://10.0.0.8/ipp/print",
        "Counter": "usb://EPSON/Counter",
        "Shared": "ipp://server:631/printers/Counter",
        "Shared_mac": "dnssd://Counter%20%40%20iMac._ipp._tcp.local./cups?uuid=1",
    }
    lpstat = lambda _, name: f"device for {name}: {links[name]}\n" if name in links else ""  # noqa: E731
    assert [n for n in [*links, "Gone"] if found.only_takes_pages(n, lpstat)] == ["HP_Smart_Tank", "Laser"]

    queue = "HP-16  ana  1024   Sat Dec 26 01:12:46 2026\nHP-17  ana  1024   Sat Dec  5 01:13:20 2026\n"
    stuck = lambda text, at: found.stuck_jobs("HP", at, lambda *_: text)  # noqa: E731
    assert stuck(queue, datetime(2026, 12, 26, 1, 13)) == 2
    assert stuck(queue.splitlines()[0], datetime(2026, 12, 26, 1, 13)) == 0  # just sent
    assert stuck("", datetime(2026, 12, 26)) == stuck("HP-16 ana 1024 26.12.2026", datetime(2027, 1, 1)) == 0

    ran = []
    monkeypatch.setattr(printer.subprocess, "run", lambda command, **_: ran.append(command))
    monkeypatch.setattr(printer.sys, "platform", "darwin")
    monkeypatch.setattr(printer, "only_takes_pages", lambda target: True)
    monkeypatch.setattr(printer, "stuck_jobs", lambda target: 0)
    with pytest.raises(printer.PrinterError, match="Choose Office printer"):
        printer.send("system", "HP", b"raw")
    monkeypatch.setattr(printer, "stuck_jobs", lambda target: 3)
    with pytest.raises(printer.PrinterError, match="3 older jobs are stuck"):
        printer.send("system", "HP", Page())
    assert ran == []
