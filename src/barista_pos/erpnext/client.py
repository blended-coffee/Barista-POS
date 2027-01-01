"""Small client for ERPNext's built-in API."""

import html
import json
import re
from urllib.parse import urljoin, urlsplit

import httpx

PAGE = 500


class ERPNextError(Exception):
    """Message is shown to the user."""


class PermissionDenied(ERPNextError):
    pass


class Unanswered(ERPNextError):
    """The request may or may not have been carried out."""


def site_address(text: str) -> str:
    """The address as typed, tidied. This computer's own may leave out http://, as in localhost:8000."""
    text = text.strip().rstrip("/")
    if "://" not in text and re.match(r"(localhost|127(\.\d+){3}|\[::1\])(:\d+)?(/|$)", text, re.IGNORECASE):
        return "http://" + text
    return text


class Unreachable(ERPNextError):
    """Nothing was sent."""


class ERPNextClient:
    def __init__(self, site_url: str, api_key: str, api_secret: str, transport=None):
        site_url = site_address(site_url)
        parts = urlsplit(site_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ERPNextError("Enter the full site address, such as https://shop.example.com.")
        if not api_key or not api_secret:
            raise ERPNextError("Enter the API key and secret.")
        self.site_url = site_url
        self._http = httpx.Client(
            timeout=httpx.Timeout(30, connect=10),
            headers={"Authorization": f"token {api_key}:{api_secret}", "Accept": "application/json"},
            transport=transport,
        )

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._http.close()

    def call(self, method: str, timeout: float = 30, **params):
        params = {k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items()}
        limits = httpx.Timeout(timeout, connect=min(timeout, 10))
        return self._request("GET", method, params=params, timeout=limits).get("message")

    def post(self, method: str, timeout: float = 150, **body):
        """Make a change. Raises Unanswered if ERPNext may have made it without telling us."""
        return self._request("POST", method, json=body, timeout=httpx.Timeout(timeout, connect=10)).get("message")

    def get_doc(self, doctype: str, name: str) -> dict:
        return self.call("frappe.client.get", doctype=doctype, name=name)

    def get_all(self, doctype: str, fields: list[str], filters=None, parent: str = "") -> list[dict]:
        """Every matching record, read page by page."""
        rows: list[dict] = []
        params = {"doctype": doctype, "fields": fields, "filters": filters or [], "order_by": "name asc"}
        if parent:
            params["parent"] = parent
        while True:
            page = self.call(
                "frappe.client.get_list", **params, limit_start=len(rows), limit_page_length=PAGE
            )
            rows += page or []
            if len(page or []) < PAGE:
                return rows

    def download(self, path: str) -> bytes:
        url = urljoin(self.site_url + "/", path)
        # Never send the API key to another host.
        if urlsplit(url)[:2] != urlsplit(self.site_url)[:2]:
            raise ERPNextError("Image is stored on another site.")
        response = self._http.get(url)
        response.raise_for_status()
        return response.content

    def _request(self, verb: str, method: str, **kwargs) -> dict:
        try:
            response = self._http.request(verb, f"{self.site_url}/api/method/{method}", **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise Unreachable(f"Can't reach {self.site_url}: {e}") from None
        except httpx.TimeoutException:
            raise Unanswered("ERPNext took too long to answer.") from None
        except httpx.HTTPError as e:
            raise Unanswered(f"The connection to {self.site_url} broke off: {e}") from None
        if response.status_code in (502, 503, 504):
            raise Unanswered(f"ERPNext didn't answer (error {response.status_code}).")
        if response.is_success:
            try:
                return response.json()
            except ValueError:
                raise Unanswered("That address answered, but not as an ERPNext site.") from None
        if response.is_redirect:
            raise ERPNextError(f"The site redirects to {response.headers.get('location')}. Use that address.")
        detail = _server_message(response)
        if response.status_code == 401:
            raise ERPNextError("ERPNext rejected the API key or secret.")
        if response.status_code == 403:
            raise PermissionDenied(detail or "This user doesn't have permission.")
        if response.status_code == 404:
            raise ERPNextError(detail or "Not found in ERPNext.")
        raise ERPNextError(detail or f"ERPNext returned error {response.status_code}.")


def _server_message(response: httpx.Response) -> str:
    try:
        body = response.json()
        messages = []
        for raw in json.loads(body.get("_server_messages") or "[]"):
            entry = json.loads(raw) if isinstance(raw, str) else raw
            messages.append(entry.get("message", "") if isinstance(entry, dict) else str(entry))
        text = " ".join(m for m in messages if m) or body.get("exception") or ""
    except (ValueError, AttributeError, TypeError):
        return ""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())
