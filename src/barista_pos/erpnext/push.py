"""Send finished sales to ERPNext as Sales Invoices.

Sales Invoice with is_pos, not POS Invoice: the latter needs an open POS Opening Entry, which v16
wants dated today, so it can't take yesterday's sales.
"""

import re
from decimal import Decimal

from ..core.loyalty import POINTS
from ..core.sales import SalesStore, maybe_running
from .client import ERPNextClient, ERPNextError, PermissionDenied, Unanswered, Unreachable
from .kitchen import installed, submit_invoice, walk_in_customer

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
    card = sale.get("loyalty") or {}
    payments = [
        # What was kept, not what was handed over, so there is no change to book.
        {"mode_of_payment": p["mode"], "amount": float(p["amount"]), "reference_no": p["reference"]}
        for p in sale["payments"] if p["type"] != POINTS
    ]
    if card.get("used") and not payments:  # ERPNext wants a payment mode, even if points paid for all of it
        payments = [{"mode_of_payment": card["zero_mode"], "amount": 0}]
    day, clock = sale["closed_at"][:10], sale["closed_at"][11:19]
    return {
        "doctype": "Sales Invoice", "is_pos": 1, "pos_profile": source["pos_profile"],
        "company": source["company"], "customer": source["customer"] or profile["customer"],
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
                # Otherwise ERPNext won't submit a stock item whose cost it doesn't know.
                "allow_zero_valuation_rate": 1,
            }
            for x in sale["lines"]
        ],
        "payments": payments,
        **_loyalty(card),
    }


def _loyalty(card: dict) -> dict:
    """What a loyalty card of ERPNext's changes. ERPNext gives the points when the invoice is submitted."""
    if card.get("source") != "erpnext":
        return {}
    out = {"customer": card["customer"], "loyalty_program": card["program"]}
    if card["used"]:
        out |= {"redeem_loyalty_points": 1, "loyalty_points": card["used"], "loyalty_amount": float(card["amount"])}
    return out


def problem(sale: dict, profile: dict, erpnext_items: set[str], modes: set[str]) -> str:
    """Why this sale can't go to ERPNext yet, if it can't."""
    local = [x["name"] for x in sale["lines"] if x["item_code"] not in erpnext_items]
    if local:
        return f"{', '.join(dict.fromkeys(local))} isn't in ERPNext. Add it there, then press Sync ERPNext."
    if not ((sale["erpnext"] or profile)["customer"] or profile["customer"]):
        return "The POS Profile has no customer. Set one in ERPNext, or update barista_app there, then press Sync ERPNext."
    if not sale["erpnext"]:
        if sale["taxes"] or profile["taxes"]:
            return "It was sold before this register used the POS Profile, so its taxes don't match. Enter it by hand."
    if (card := sale.get("loyalty")) and card["source"] == "local" and card["used"]:
        return "It was partly paid with this shop's own loyalty points, which ERPNext doesn't know. Enter it by hand."
    missing = [p["mode"] for p in sale["payments"] if p["type"] != POINTS and p["mode"] not in modes]
    if missing:
        return f"The payment mode {missing[0]} isn't in the POS Profile. Add it there, then press Sync ERPNext."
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
    """Sales that were sent before are only looked at again, and submitted if they are still drafts.

    Returns how many were sent and submitted, and how many were held back, refused, sent with a different total,
    left as drafts because ERPNext wouldn't submit them, or are gone from ERPNext.

    Each outcome is stored as soon as it is known, so stopping halfway loses nothing.
    """
    result = {"sent": 0, "held": 0, "refused": 0, "different": 0, "submitted": 0, "drafts": 0, "gone": 0}
    if any(maybe_running(s) for s in sales):
        raise ERPNextError("ERPNext may still be working on the last send. Try again in 5 minutes.")
    if not profile["customer"]:  # items were last downloaded before the site had one to offer
        profile = {**profile, "customer": walk_in_customer(client)}
    ready = []
    created = [(s, s["erpnext_name"]) for s in sales if s["erpnext_name"]]
    for sale in sales:
        if sale["erpnext_name"]:
            continue
        if reason := problem(sale, profile, erpnext_items, modes):
            store.not_sent([sale["id"]], reason)
            result["held"] += 1
        else:
            ready.append(sale)
    if not ready and not created:
        return result

    progress("Checking what ERPNext already has")
    new = []
    inserted = set()
    existing = _existing(client, ready) if ready else {}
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
            inserted.add(name)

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
            result["sent"] += not sale["erpnext_name"]
            row = rows.get(name)
            if not row or row["docstatus"] == 2:
                store.sent(sale["id"], name, f"{name} was {'cancelled in' if row else 'removed from'} ERPNext.", done=True)
                result["gone"] += 1
                continue
            note = ""
            theirs = Decimal(str(row.get("rounded_total") or row.get("grand_total") or 0))
            if round(theirs, 2) != Decimal(sale["total"]):
                note = f"ERPNext's total is {theirs:,.2f}, not {Decimal(sale['total']):,.2f}. Check {name}."
                result["different"] += 1
            elif not row["docstatus"]:
                matching.append((sale, name))
            store.sent(sale["id"], name, note, done=row["docstatus"] == 1)

    if submit and matching:
        _submit(client, store, matching, inserted, result, progress)
    return result


def _update_draft(client: ERPNextClient, name: str) -> None:
    """Bring a draft from an earlier send up to date. Only this is changed, as someone may have corrected the rest."""
    doc = client.get_doc("Sales Invoice", name)
    missing = [x for x in doc["items"] if not x.get("allow_zero_valuation_rate")]
    if doc["docstatus"] or not missing:
        return
    for item in missing:
        item["allow_zero_valuation_rate"] = 1
    client.post("frappe.client.save", doc=doc)  # refused if someone changed it in the meantime


def _submit(
    client: ERPNextClient, store: SalesStore, drafts: list[tuple[dict, str]], inserted: set[str], result: dict, progress,
) -> None:
    """Those that can't be submitted stay drafts, with the reason, and are tried again with the next send."""

    def outcome(sale: dict, name: str, reason: str) -> None:
        store.sent(sale["id"], name, reason, done=not reason)
        result["drafts" if reason else "submitted"] += 1

    ready = []
    for sale, name in drafts:
        if name not in inserted:
            progress(f"Updating {name}")
            try:
                _update_draft(client, name)
            except (Unanswered, Unreachable) as e:
                raise type(e)(f"{e} Some invoices are still drafts. Send again to submit them.") from None
            except ERPNextError as e:
                outcome(sale, name, f"{name} is still a draft: it couldn't be updated. {e}")
                continue
        ready.append((sale, name))
    drafts = ready

    if installed(client):
        for number, (sale, name) in enumerate(drafts, 1):
            progress(f"Submitting {number} of {len(drafts)}")
            try:
                submit_invoice(client, name)
            except (Unanswered, Unreachable) as e:
                raise type(e)(f"{e} Some invoices are still drafts. Send again to submit them.") from None
            except ERPNextError as e:
                outcome(sale, name, f"{name} is still a draft. {e}")
            else:
                outcome(sale, name, "")
        return
    # Without barista_app, ERPNext only says which ones failed.
    for start in range(0, len(drafts), SUBMIT_BATCH):
        progress("Submitting")
        part = drafts[start : start + SUBMIT_BATCH]
        failed = client.post(
            "frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
            doctype="Sales Invoice", docnames=[name for _, name in part], action="submit",
        ) or []
        for sale, name in part:
            outcome(sale, name, f"{name} is still a draft: it couldn't be submitted. Open it in ERPNext." if name in failed else "")
