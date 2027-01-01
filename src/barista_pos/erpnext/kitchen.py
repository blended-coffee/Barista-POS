"""The calls to barista_app. The contract is docs/pos_api.md there."""

from decimal import Decimal

from .client import ERPNextClient, ERPNextError, Unanswered, Unreachable

API_VERSION = 1
METHODS = "barista_app.api.pos."


def _check(answer) -> dict:
    if not isinstance(answer, dict) or "api_version" not in answer:
        raise ERPNextError("barista_app gave an answer this POS doesn't understand.")
    if answer["api_version"] != API_VERSION:
        raise ERPNextError("This POS and barista_app don't match. Update the older one.")
    return answer


def installed(client: ERPNextClient) -> bool:
    """Whether the site has barista_app."""
    return "barista_app" in (client.call("frappe.utils.change_log.get_versions") or {})


def walk_in_customer(client: ERPNextClient) -> str:
    """Who to sell to when the POS Profile has no customer. Empty if the site doesn't say."""
    return _check(client.call(METHODS + "info")).get("walk_in_customer") or "" if installed(client) else ""


def submit_invoice(client: ERPNextClient, name: str) -> None:
    """Raises ERPNextError with the reason if it stays a draft."""
    _check(client.post(METHODS + "submit_invoice", name=name))


def loyalty_card(client: ERPNextClient, pos_profile: str, card: str) -> dict:
    """Whose card it is, as the dict core/loyalty.py describes. Raises ERPNextError with the reason if it can't be used."""
    try:
        # A customer is waiting, so give up early.
        answer = _check(client.call(METHODS + "loyalty_card", timeout=8, pos_profile=pos_profile, card=card))
    except (Unanswered, Unreachable):
        raise
    except ERPNextError as e:
        if "Failed to get method" in str(e) or "not installed" in str(e):
            raise ERPNextError("Loyalty cards need the latest barista_app on your ERPNext site.") from None
        raise
    if not answer.get("ok"):
        raise ERPNextError(str(answer.get("reason") or "ERPNext doesn't accept this loyalty card."))
    try:
        return {
            "source": "erpnext", "card": card, "holder": str(answer["customer_name"]), "customer": answer["customer"],
            "program": answer["loyalty_program"], "points": int(answer["points"]),
            "value": str(Decimal(answer["point_value"])), "online": True, "note": str(answer.get("note") or ""),
        }
    except (KeyError, TypeError, ValueError, ArithmeticError):
        raise ERPNextError("barista_app gave an answer this POS doesn't understand.") from None


def check(client: ERPNextClient, pos_profile: str) -> str:
    """The version of barista_app. Raises ERPNextError with what stops orders from being sent, if anything."""
    if not installed(client):
        raise ERPNextError("Connected, but barista_app isn't installed on that site.")
    answer = _check(client.call(METHODS + "info"))
    if pos_profile not in answer["pos_profiles"]:
        raise ERPNextError(f"This user can't send orders for the POS Profile {pos_profile}.")
    return str(answer.get("version") or "")


def send_orders(client: ERPNextClient, requests: list[dict]) -> dict[str, dict]:
    """The answer to each request the site has dealt with, by request id."""
    answer = _check(client.post(METHODS + "send_orders", timeout=20, requests=requests))
    try:
        return {r["id"]: {"reason": "" if r["ok"] else str(r["reason"]), "number": str(r.get("number") or "")}
                for r in answer["results"]}
    except (KeyError, TypeError):
        raise ERPNextError("barista_app gave an answer this POS doesn't understand.") from None
