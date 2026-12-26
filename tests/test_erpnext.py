import json
from decimal import Decimal as D

import httpx
import pytest

from barista_pos.db import Database
from barista_pos.erpnext import client as client_module
from barista_pos.erpnext.client import ERPNextClient, ERPNextError, PermissionDenied, site_address
from barista_pos.erpnext.pull import check_access, pull_catalog, rules_from_profile

DOCS = {
    "POS Profile": {
        "company": "Shop", "customer": "Walk-in", "selling_price_list": "Retail", "currency": "PHP",
        "taxes_and_charges": "VAT", "item_groups": [{"item_group": "Goods"}], "update_stock": 1,
        "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "Card"}],
    },
    "Sales Taxes and Charges Template": {
        "taxes": [{"idx": 1, "charge_type": "On Net Total", "account_head": "VAT - S", "rate": 12, "included_in_print_rate": 1}]
    },
    "Currency": {"symbol": "₱", "smallest_currency_fraction_value": 0.01},
}


def make_item(name, group="Mugs", **kw):
    return {"name": name, "item_name": name.title(), "item_group": group, "stock_uom": "Nos", **kw}


def lists():
    return {
        "Item Group": [
            {"name": "All", "parent_item_group": "", "lft": 1, "rgt": 8},
            {"name": "Goods", "parent_item_group": "All", "lft": 2, "rgt": 5},
            {"name": "Mugs", "parent_item_group": "Goods", "lft": 3, "rgt": 4},
            {"name": "Internal", "parent_item_group": "All", "lft": 6, "rgt": 7},
        ],
        "Item": [make_item("MUG"), make_item("CUP", sales_uom="Box"), make_item("FREE"), make_item("HIDDEN", "Internal")],
        "Item Price": [
            {"item_code": "MUG", "uom": "Nos", "price_list_rate": 90, "valid_from": "2020-01-01"},
            {"item_code": "MUG", "uom": "Nos", "price_list_rate": 125, "valid_from": "2024-01-01"},
            {"item_code": "MUG", "uom": "Nos", "price_list_rate": 1, "valid_from": "2999-01-01"},
            {"item_code": "MUG", "uom": "Nos", "price_list_rate": 2, "customer": "VIP", "valid_from": "2025-01-01"},
            {"item_code": "CUP", "uom": "Nos", "price_list_rate": 10},
        ],
        "UOM Conversion Detail": [
            {"parent": "CUP", "uom": "Box", "conversion_factor": 12}, {"parent": "MUG", "uom": "Case", "conversion_factor": 6},
        ],
        "Item Barcode": [
            {"parent": "MUG", "barcode": "111", "uom": ""}, {"parent": "MUG", "barcode": "222", "uom": "Case"},
            {"parent": "HIDDEN", "barcode": "333"},
        ],
        "Item Tax Template": [{"name": "Zero"}],
        "Item Tax Template Detail": [{"parent": "Zero", "tax_type": "VAT - S", "tax_rate": 0}],
        "Item Tax:Item Group": [{"parent": "Goods", "item_tax_template": "Zero", "idx": 1}],
        "Mode of Payment": [{"name": "Cash", "type": "Cash"}, {"name": "Card", "type": "Bank"}],
    }


def fake_site(data, denied=()):
    def handler(request):
        assert request.headers["Authorization"] == "token k:s"
        q = dict(request.url.params)
        method = request.url.path.rsplit("/", 1)[-1]
        if q.get("doctype") in denied:
            return httpx.Response(403, json={"_server_messages": json.dumps([json.dumps({"message": "<b>No</b> access"})])})
        if method == "frappe.client.get":
            return httpx.Response(200, json={"message": DOCS[q["doctype"]]})
        if method.endswith("get_versions"):
            return httpx.Response(200, json={"message": {"erpnext": {"version": "15.115.0"}}})
        rows = data.get(f"{q['doctype']}:{q.get('parent')}", data.get(q["doctype"], []))
        start = int(q.get("limit_start", 0))
        return httpx.Response(200, json={"message": rows[start : start + int(q["limit_page_length"])]})

    return ERPNextClient("https://shop.test/", "k", "s", httpx.MockTransport(handler))


@pytest.mark.parametrize("page", [1, 2, 500])
def test_pull_and_store(monkeypatch, page):
    monkeypatch.setattr(client_module, "PAGE", page)
    catalog = pull_catalog(fake_site(lists()), "Main")
    db = Database(":memory:")
    db.replace_catalog(catalog)
    assert db.count_items() == 3 and db.groups() == ["Mugs"]
    mug = db.item_by_barcode("111")
    assert mug["rate"] == D(125) and mug["tax_rates"] == {"VAT - S": "0"}
    case = db.item_by_barcode("222")
    assert (case["uom"], case["rate"]) == ("Case", D(750))
    cup = db.item_by_barcode("CUP")
    assert (cup["uom"], cup["rate"]) == ("Box", D(120))
    assert db.item_by_barcode("FREE")["rate"] is None and db.item_by_barcode("333") is None
    rules = rules_from_profile(db.profile())
    assert rules.taxes[0].inclusive and not rules.unrounded_inclusive_net and rules.smallest_fraction == D("0.01")
    assert [i["item_code"] for i in db.find_items("mu")] == ["MUG"]
    assert db.find_items("%") == []


def test_failed_store_keeps_old_catalog():
    db = Database(":memory:")
    catalog = pull_catalog(fake_site(lists()), "Main")
    db.replace_catalog(catalog)
    with pytest.raises(Exception):
        db.replace_catalog({**catalog, "items": catalog["items"][:1] * 2})
    assert db.count_items() == 3


def test_errors():
    site = fake_site(lists(), denied={"Item Price"})
    with pytest.raises(PermissionDenied, match="No.*access"):
        pull_catalog(site, "Main")
    assert check_access(site) == ["Can't read Item Price. The role “Sales Master Manager” allows it."]
    with pytest.raises(ERPNextError):
        ERPNextClient("shop.test", "k", "s")
    with pytest.raises(ERPNextError, match="another site"):
        site.download("https://evil.test/x.png")


@pytest.mark.parametrize("typed, address", [
    ("localhost:8000", "http://localhost:8000"), (" 127.0.0.1:8000/ ", "http://127.0.0.1:8000"),
    ("LOCALHOST", "http://LOCALHOST"), ("[::1]:8000", "http://[::1]:8000"),
    ("http://localhost:8000/", "http://localhost:8000"), ("https://shop.test/", "https://shop.test"),
    ("shop.test", "shop.test"), ("localhost.evil.test", "localhost.evil.test"),
])
def test_site_address(typed, address):
    assert site_address(typed) == address
    if "://" in address:
        assert ERPNextClient(typed, "k", "s").site_url == address
    else:
        with pytest.raises(ERPNextError, match="full site address"):
            ERPNextClient(typed, "k", "s")


@pytest.mark.parametrize("apps, customer", [({}, ""), ({"barista_app": {}}, "Walk-in Customer")])
def test_profile_without_a_customer(monkeypatch, apps, customer):
    monkeypatch.setitem(DOCS, "POS Profile", {**DOCS["POS Profile"], "customer": None})
    site, real = fake_site(lists()), ERPNextClient.call
    answers = {
        "frappe.utils.change_log.get_versions": {"erpnext": {"version": "16.0.0"}, **apps},
        "barista_app.api.pos.info": {"api_version": 1, "pos_profiles": ["Main"], "walk_in_customer": "Walk-in Customer"},
    }
    monkeypatch.setattr(ERPNextClient, "call", lambda self, m, **kw: answers[m] if m in answers else real(self, m, **kw))
    assert pull_catalog(site, "Main")["profile"]["customer"] == customer
