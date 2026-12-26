"""Download everything needed to sell offline: profile, payment modes, taxes, items, prices."""

import hashlib
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from ..core.totals import NOT_APPLICABLE, Rules, Tax, dec, tax_problems
from .client import ERPNextClient, ERPNextError, PermissionDenied
from .kitchen import walk_in_customer

# What we read, and the standard role that grants it.
NEEDED = {
    "POS Profile": "Accounts User",
    "Mode of Payment": "Accounts User",
    "Item": "Accounts User",
    "Item Group": "Accounts User",
    "Item Tax Template": "Accounts User",
    "Item Price": "Sales Master Manager",
    "Sales Taxes and Charges Template": "Sales Master Manager",
}


def check_access(client: ERPNextClient) -> list[str]:
    """Problems that would stop a download. Empty means ready."""
    problems = []
    for doctype, role in NEEDED.items():
        try:
            client.call("frappe.client.get_list", doctype=doctype, fields=["name"], limit_page_length=1)
        except PermissionDenied:
            problems.append(f"Can't read {doctype}. The role “{role}” allows it.")
    return problems


def list_profiles(client: ERPNextClient) -> list[str]:
    return [p["name"] for p in client.get_all("POS Profile", ["name"], [["disabled", "=", 0]])]


def pull_catalog(client: ERPNextClient, profile_name: str, progress=lambda text: None) -> dict:
    today = date.today().isoformat()
    progress("Reading the POS Profile")
    profile = client.get_doc("POS Profile", profile_name)
    price_list = profile.get("selling_price_list")
    if not price_list:
        raise ERPNextError(f"POS Profile {profile_name} has no price list.")

    taxes = _taxes(client, profile)
    problems = tax_problems(taxes)
    if problems:
        raise ERPNextError("This tax setup isn't supported. " + " ".join(problems))

    progress("Reading items")
    groups = {
        g["name"]: g for g in client.get_all("Item Group", ["name", "parent_item_group", "lft", "rgt"])
    }
    items = client.get_all(
        "Item",
        ["name", "item_name", "item_group", "stock_uom", "sales_uom", "image", "has_serial_no", "has_batch_no"],
        [["disabled", "=", 0], ["has_variants", "=", 0], ["is_sales_item", "=", 1], ["is_fixed_asset", "=", 0]],
    )
    allowed = _allowed_groups(profile, groups)
    if allowed is not None:
        items = [i for i in items if i["item_group"] in allowed]

    progress("Reading prices")
    prices = _prices(client, price_list, profile.get("currency"), today)
    factors = {
        (r["parent"], r["uom"]): dec(r["conversion_factor"])
        for r in _children(client, "UOM Conversion Detail", "Item", ["uom", "conversion_factor"])
    }
    progress("Reading barcodes and item taxes")
    barcodes = _children(client, "Item Barcode", "Item", ["barcode", "uom"])
    item_taxes = _item_tax_resolver(client, profile, groups, today)

    by_code, out_items = {}, []
    for item in items:
        code, stock_uom = item["name"], item["stock_uom"]
        uom = item.get("sales_uom") or stock_uom
        rate = _price(prices, factors, code, uom, stock_uom)
        if rate is None:
            uom, rate = stock_uom, _price(prices, factors, code, stock_uom, stock_uom)
        if rate is None and code in prices:
            uom, rate = next(iter(prices[code].items()))
        by_code[code] = item
        out_items.append(
            {
                "item_code": code,
                "name": item.get("item_name") or code,
                "item_group": item["item_group"],
                "uom": uom,
                "rate": rate,
                "image": item.get("image") or "",
                "tax_rates": item_taxes(item),
                "tracked": bool(item.get("has_serial_no") or item.get("has_batch_no")),
            }
        )

    sell_uom = {i["item_code"]: (i["uom"], i["rate"]) for i in out_items}
    out_barcodes = []
    for b in barcodes:
        item = by_code.get(b["parent"])
        if not item or not b.get("barcode"):
            continue
        uom, rate = sell_uom[b["parent"]]
        if b.get("uom") and b["uom"] != uom:
            uom = b["uom"]
            rate = _price(prices, factors, b["parent"], uom, item["stock_uom"])
        out_barcodes.append({"barcode": b["barcode"], "item_code": b["parent"], "uom": uom, "rate": rate})

    return {
        "items": out_items,
        "barcodes": out_barcodes,
        "payment_modes": _payment_modes(client, profile),
        "profile": {
            "name": profile_name,
            "company": profile.get("company"),
            "customer": profile.get("customer") or walk_in_customer(client),
            "warehouse": profile.get("warehouse"),
            "update_stock": int(profile.get("update_stock") or 0),
            "price_list": price_list,
            "currency": profile.get("currency"),
            "taxes_and_charges": profile.get("taxes_and_charges") or "",
            "taxes": [vars(t) for t in taxes],
            "round_total": not profile.get("disable_rounded_total"),
            "downloaded_at": datetime.now().isoformat(timespec="seconds"),
            **_currency(client, profile.get("currency")),
            "erpnext_major": _major_version(client),
        },
    }


def rules_from_profile(profile: dict | None) -> Rules:
    if not profile:
        return Rules()
    taxes = [
        Tax(**{**t, "rate": Decimal(t["rate"]), "amount": Decimal(t["amount"])}) for t in profile["taxes"]
    ]
    return Rules(
        taxes=taxes,
        round_total=profile["round_total"],
        smallest_fraction=Decimal(profile["smallest_fraction"]),
        unrounded_inclusive_net=profile["erpnext_major"] >= 16,
    )


def download_images(client: ERPNextClient, items: list[dict], folder: Path, progress=lambda text: None) -> int:
    """Fetch pictures we don't have yet. A missing picture never blocks selling. Returns failures."""
    folder.mkdir(parents=True, exist_ok=True)
    wanted = [i["image"] for i in items if i["image"] and not image_path(folder, i["image"]).exists()]
    failed = 0
    for n, image in enumerate(wanted, 1):
        progress(f"Downloading pictures, {n} of {len(wanted)}")
        try:
            data = client.download(image)
            target = image_path(folder, image)
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)
        except Exception:  # any bad picture is skipped; the tile shows the name instead
            failed += 1
    return failed


def image_path(folder: Path, image: str) -> Path:
    return folder / hashlib.sha256(image.encode()).hexdigest()[:32]


def _children(client, doctype, parenttype, fields, extra=()) -> list[dict]:
    return client.get_all(
        doctype, ["parent", *fields], [["parenttype", "=", parenttype], *extra], parent=parenttype
    )


def _taxes(client, profile) -> list[Tax]:
    template = profile.get("taxes_and_charges")
    if not template:
        return []
    doc = client.get_doc("Sales Taxes and Charges Template", template)
    return [
        Tax(
            charge_type=t.get("charge_type") or "",
            account_head=t.get("account_head") or "",
            rate=dec(t.get("rate")),
            amount=dec(t.get("tax_amount")),
            description=t.get("description") or "",
            row_id=int(t.get("row_id") or 0),
            inclusive=bool(t.get("included_in_print_rate")),
        )
        for t in sorted(doc.get("taxes") or [], key=lambda t: t.get("idx") or 0)
    ]


def _allowed_groups(profile, groups) -> set[str] | None:
    chosen = [groups[r["item_group"]] for r in profile.get("item_groups") or [] if r["item_group"] in groups]
    if not profile.get("item_groups"):
        return None
    return {n for n, g in groups.items() if any(c["lft"] <= g["lft"] and g["rgt"] <= c["rgt"] for c in chosen)}


def _prices(client, price_list, currency, today) -> dict[str, dict[str, Decimal]]:
    rows = client.get_all(
        "Item Price",
        ["item_code", "uom", "price_list_rate", "currency", "valid_from", "valid_upto", "customer", "batch_no"],
        [["price_list", "=", price_list], ["selling", "=", 1]],
    )
    prices: dict[str, dict[str, Decimal]] = {}
    # Oldest first, so the most recent valid price wins.
    for r in sorted(rows, key=lambda r: r.get("valid_from") or ""):
        if r.get("customer") or r.get("batch_no"):
            continue
        if (r.get("valid_from") or today) > today or (r.get("valid_upto") or today) < today:
            continue
        if currency and r.get("currency") and r["currency"] != currency:
            raise ERPNextError(f"Price list {price_list} is in {r['currency']}, but the POS Profile uses {currency}.")
        prices.setdefault(r["item_code"], {})[r.get("uom") or ""] = dec(r["price_list_rate"])
    return prices


def _price(prices, factors, code, uom, stock_uom) -> Decimal | None:
    by_uom = prices.get(code, {})
    if uom in by_uom:
        return by_uom[uom]
    base = by_uom.get(stock_uom, by_uom.get(""))
    if base is None:
        return None
    if uom == stock_uom:
        return base
    factor = factors.get((code, uom))
    return base * factor if factor else None


def _item_tax_resolver(client, profile, groups, today):
    """Return a function giving an item's tax overrides, using ERPNext's lookup order."""
    company, category = profile.get("company"), profile.get("tax_category") or ""
    templates = {
        t["name"]
        for t in client.get_all("Item Tax Template", ["name"], [["disabled", "=", 0], ["company", "=", company]])
    }
    rates: dict[str, dict] = {}
    fields = ["tax_type", "tax_rate"]
    if _major_version(client) >= 16:
        fields.append("not_applicable")
    for r in _children(client, "Item Tax Template Detail", "Item Tax Template", fields):
        rates.setdefault(r["parent"], {})[r["tax_type"]] = (
            NOT_APPLICABLE if r.get("not_applicable") else dec(r["tax_rate"])
        )
    fields = ["item_tax_template", "tax_category", "valid_from", "minimum_net_rate", "maximum_net_rate", "idx"]

    def load(parenttype):
        found: dict[str, list] = {}
        for r in _children(client, "Item Tax", parenttype, fields):
            if r["item_tax_template"] not in templates:
                continue
            if dec(r.get("maximum_net_rate")) or dec(r.get("minimum_net_rate")):
                raise ERPNextError(
                    f"{parenttype} {r['parent']} has tax that depends on its price, which isn't supported."
                )
            found.setdefault(r["parent"], []).append(r)
        return found

    on_item, on_group = load("Item"), load("Item Group")

    def pick(rows) -> str | None:
        dated = [r for r in rows if r.get("valid_from") and r["valid_from"] <= today]
        rows = (
            sorted(dated, key=lambda r: r["valid_from"], reverse=True)
            if dated
            else sorted((r for r in rows if not r.get("valid_from")), key=lambda r: r["idx"])
        )
        return next((r["item_tax_template"] for r in rows if (r.get("tax_category") or "") == category), None)

    def resolve(item) -> dict:
        template = pick(on_item.get(item["name"], []))
        group = item["item_group"]
        while not template and group in groups:
            template = pick(on_group.get(group, []))
            group = groups[group].get("parent_item_group")
        return rates.get(template, {})

    return resolve


def _payment_modes(client, profile) -> list[dict]:
    types = {m["name"]: m.get("type") or "" for m in client.get_all("Mode of Payment", ["name", "type"])}
    modes = [
        {"mode": p["mode_of_payment"], "type": types.get(p["mode_of_payment"], ""), "is_default": int(p.get("default") or 0)}
        for p in profile.get("payments") or []
    ]
    if not modes:
        raise ERPNextError("The POS Profile has no payment methods.")
    return modes


def _currency(client, currency) -> dict:
    info = client.get_doc("Currency", currency) if currency else {}
    return {
        "symbol": info.get("symbol") or currency or "",
        "smallest_fraction": str(info.get("smallest_currency_fraction_value") or 0),
    }


def _major_version(client) -> int:
    cached = getattr(client, "_major", None)
    if cached is None:
        versions = client.call("frappe.utils.change_log.get_versions") or {}
        version = (versions.get("erpnext") or {}).get("version", "")
        if not version[:2].isdigit():
            raise ERPNextError("Couldn't find ERPNext on that site.")
        cached = client._major = int(version[:2])
    return cached
