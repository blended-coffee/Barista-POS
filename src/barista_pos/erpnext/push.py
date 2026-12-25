"""Send finished sales to ERPNext as Sales Invoices.

Sales Invoice with is_pos, not POS Invoice: the latter needs an open POS Opening Entry, which v16
wants dated today, so it can't take yesterday's sales.
"""

import re
from decimal import Decimal

from ..core.sales import SalesStore, maybe_running
from .client import ERPNextClient, ERPNextError, PermissionDenied, Unanswered

BATCH = 25  # ERPNext allows 200, but each request must finish before the web server gives up
SUBMIT_BATCH = 19  # from 20 on, ERPNext submits in the background and doesn't report back
ORDER_TYPES = {"dine_in": "Dine in", "to_go": "To Go"}


def reference(sale: dict) -> str:
    return sale["uuid"][:12]


def remarks(sale: dict) -> str:
    """The receipt number comes first and the reference last: together they prevent duplicates."""
    parts = [sale["receipt_no"]]
    if sale["order_type"] in ORDER_TYPES:
        parts += [ORDER_TYPES[sale["order_type"]], sale["table"] and f"Table {sale['table']}", f"Server {sale['server']}"]
    parts += [sale["customer_name"], f"Cashier {sale['cashier']}"]
    parts += [f"{p['mode']} {p['reference']}" for p in sale["payments"] if p["reference"]]
    # A name typed by a person must not look like a separator.
    return " | ".join(str(p).replace("|", "/") for p in parts if p) + f" | ref {reference(sale)}"


def invoice(sale: dict, profile: dict) -> dict:
    source = sale["erpnext"] or {**profile, "pos_profile": profile["name"]}
    day, clock = sale["closed_at"][:10], sale["closed_at"][11:19]
    return {
        "doctype": "Sales Invoice", "is_pos": 1, "pos_profile": source["pos_profile"],
        "company": source["company"], "customer": source["customer"],
        "set_posting_time": 1, "posting_date": day, "posting_time": clock, "due_date": day,
        "currency": source["currency"], "selling_price_list": source["price_list"],
        "update_stock": source["update_stock"], "set_warehouse": source["warehouse"],
        # ERPNext copies the tax rows from the template, with their cost centres.
        "taxes_and_charges": source["taxes_and_charges"],
        "disable_rounded_total": int(not source["round_total"]),
        "ignore_pricing_rule": 1, "remarks": remarks(sale),
        "items": [
            {
                "item_code": x["item_code"], "qty": float(x["qty"]), "uom": x["uom"],
                "rate": float(x["rate"]), "price_list_rate": float(x["rate"]),
            }
            for x in sale["lines"]
        ],
        # What was kept, not what was handed over, so there is no change to book.
        "payments": [
            {"mode_of_payment": p["mode"], "amount": float(p["amount"]), "reference_no": p["reference"]}
            for p in sale["payments"]
        ],
    }


def problem(sale: dict, profile: dict, erpnext_items: set[str], modes: set[str]) -> str:
    """Why this sale can't go to ERPNext yet, if it can't."""
    local = [x["name"] for x in sale["lines"] if x["item_code"] not in erpnext_items]
    if local:
        return f"{', '.join(dict.fromkeys(local))} isn't in ERPNext. Add it there, then get items."
    if not (sale["erpnext"] or profile)["customer"]:
        return "The POS Profile has no customer. Set one in ERPNext, then get items."
    if not sale["erpnext"]:
        if sale["taxes"] or profile["taxes"]:
            return "It was sold before this register used the POS Profile, so its taxes don't match. Enter it by hand."
    missing = [p["mode"] for p in sale["payments"] if p["mode"] not in modes]
    if missing:
        return f"The payment mode {missing[0]} isn't in the POS Profile. Add it there, then get items."
    return ""


def _existing(client: ERPNextClient, sales: list[dict]) -> dict[str, dict]:
    """Invoices already made from these registers on these days, by receipt number."""
    found = {}
    days = sorted(s["closed_at"][:10] for s in sales)
    for code in {s["receipt_no"].rsplit("-", 1)[0] for s in sales}:
        for row in client.get_all(
            "Sales Invoice", ["name", "remarks", "grand_total", "rounded_total", "docstatus"],
            [["posting_date", "between", [days[0], days[-1]]], ["remarks", "like", f"{code}-%"], ["docstatus", "<", 2]],
        ):
            found[row["remarks"].split(" | ")[0].strip()] = row
    return found


def send_sales(
    client: ERPNextClient, store: SalesStore, sales: list[dict], profile: dict,
    erpnext_items: set[str], modes: set[str], submit: bool = False, progress=lambda text: None,
) -> dict:
    """Returns how many were sent, held back, refused, and sent with a different total.

    Each outcome is stored as soon as it is known, so stopping halfway loses nothing.
    """
    result = {"sent": 0, "held": 0, "refused": 0, "different": 0}
    if any(maybe_running(s) for s in sales):
        raise ERPNextError("ERPNext may still be working on the last send. Try again in 5 minutes.")
    ready = []
    for sale in sales:
        if reason := problem(sale, profile, erpnext_items, modes):
            store.not_sent([sale["id"]], reason)
            result["held"] += 1
        else:
            ready.append(sale)
    if not ready:
        return result

    progress("Checking what ERPNext already has")
    created: list[tuple[dict, str]] = []
    new = []
    existing = _existing(client, ready)
    for sale in ready:
        row = existing.get(sale["receipt_no"])
        if not row:
            new.append(sale)
        elif re.search(rf"ref {reference(sale)}\b", row["remarks"]):
            created.append((sale, row["name"]))
        else:
            store.not_sent([sale["id"]], f"ERPNext has a different sale with this number ({row['name']}). Two computers use the same register code.")
            result["refused"] += 1

    def insert(batch: list[dict]) -> None:
        ids = [s["id"] for s in batch]
        store.sending(ids)
        try:
            names = client.post("frappe.client.insert_many", docs=[invoice(s, profile) for s in batch])
        except Unanswered as e:
            raise Unanswered(f"{e} Some sales may have arrived. Send again in 5 minutes; nothing will be doubled.") from None
        except PermissionDenied:
            store.not_sent(ids)
            raise
        except ERPNextError as e:
            if len(batch) == 1:
                store.not_sent(ids, str(e))
                result["refused"] += 1
                return
            # One bad sale refuses the whole batch, so find it.
            store.not_sent(ids)
            for sale in batch:
                insert([sale])
            return
        for sale, name in zip(batch, names):
            store.sent(sale["id"], name, "Its total hasn't been compared with ERPNext's yet.")
            created.append((sale, name))

    for start in range(0, len(new), BATCH):
        progress(f"Sending {start + 1} to {min(start + BATCH, len(new))} of {len(new)}")
        insert(new[start : start + BATCH])

    progress("Comparing totals")
    matching = []
    for start in range(0, len(created), 100):
        part = created[start : start + 100]
        rows = {
            r["name"]: r
            for r in client.get_all(
                "Sales Invoice", ["name", "grand_total", "rounded_total", "docstatus"],
                [["name", "in", [name for _, name in part]]],
            )
        }
        for sale, name in part:
            row, note = rows.get(name), ""
            theirs = Decimal(str((row or {}).get("rounded_total") or (row or {}).get("grand_total") or 0))
            if not row or round(theirs, 2) != Decimal(sale["total"]):
                note = f"ERPNext's total is {theirs:,.2f}, not {Decimal(sale['total']):,.2f}. Check {name}."
                result["different"] += 1
            elif not row["docstatus"]:
                matching.append((sale, name))
            store.sent(sale["id"], name, note)
            result["sent"] += 1

    if submit:
        for start in range(0, len(matching), SUBMIT_BATCH):
            progress("Submitting")
            part = matching[start : start + SUBMIT_BATCH]
            failed = client.post(
                "frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
                doctype="Sales Invoice", docnames=[name for _, name in part], action="submit",
            ) or []
            for sale, name in part:
                if name in failed:
                    store.sent(sale["id"], name, f"{name} was saved but couldn't be submitted. Open it in ERPNext.")
                    result["refused"] += 1
    return result
