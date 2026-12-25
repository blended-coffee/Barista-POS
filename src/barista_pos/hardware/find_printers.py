"""Which printers this computer can use right now."""

import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path


RECEIPT = re.compile(
    r"\bTM[- _]?[A-Z]?\d|POS\b|\bPOS[- _]?\d|\bXP[- _]?\d|thermal|receipt|ticket|\bTSP|\bRP[- _]?\d|bixolon|\bSRP|\bCT-S|\b(58|80) ?mm", re.I
)


def looks_like_receipt_printer(name: str) -> bool:
    """A guess to start from; Setup lets the user change it. When unsure it says no, because an
    office printer given receipt commands wastes paper on nonsense."""
    return bool(RECEIPT.search(name.replace("_", " ")))


def find_printers() -> list[dict]:
    """Each has kind and target, as used for printing, a name and note to show, and whether it
    looks like an office printer.

    May take a few seconds, so call it away from the screen's thread.
    """
    if sys.platform == "win32":
        found = _windows()
    else:
        found = [*_queues(), *(_usb_devices() if sys.platform.startswith("linux") else [])]
    return [{**p, "office": p["kind"] == "system" and not looks_like_receipt_printer(p["name"])} for p in found]


def _windows() -> list[dict]:
    import win32print

    where = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    # Level 4 reads only the registry; the others wait for every network printer to answer.
    return [
        {
            "kind": "system", "target": p["pPrinterName"], "name": p["pPrinterName"],
            "note": "Offline" if p["Attributes"] & win32print.PRINTER_ATTRIBUTE_WORK_OFFLINE
            else "Network" if p["Attributes"] & win32print.PRINTER_ATTRIBUTE_NETWORK else "",
        }
        for p in win32print.EnumPrinters(where, None, 4)
    ]


def _lpstat(*options: str) -> str:
    try:
        done = subprocess.run(
            ["lpstat", *options], capture_output=True, text=True, timeout=10, env={**os.environ, "LC_ALL": "C"}
        )
    except (OSError, subprocess.TimeoutExpired):  # no print system, or it isn't running
        return ""
    return done.stdout


def only_takes_pages(target: str, lpstat=_lpstat) -> bool:
    """Whether receipt commands are sure to fail on this macOS or Linux printer.

    Printers used without a driver (AirPrint, IPP Everywhere) accept only pages, and one job of
    receipt commands can block their queue for good. A queue shared by another computer may still
    lead to a receipt printer, so it isn't counted.
    """
    link = re.search(r"^device for \S+: (\S+)", lpstat("-v", target), re.M)
    return bool(
        link
        and re.search(r"^ipps?://|\._ipps?\._tcp", link[1])
        and not re.search(r"/printers/|/cups\b|%20%40%20", link[1])
        and not looks_like_receipt_printer(target)
    )


def stuck_jobs(target: str, now: datetime | None = None, lpstat=_lpstat) -> int:
    """How many jobs wait in a macOS or Linux queue, if the oldest has been there over two minutes."""
    times = []
    for line in lpstat("-o", target).splitlines():
        try:
            times.append(datetime.strptime(" ".join(line.split()[-5:]), "%a %b %d %H:%M:%S %Y"))
        except ValueError:  # written another way: don't guess
            return 0
    return len(times) if times and (now or datetime.now()) - min(times) > timedelta(minutes=2) else 0


def _queues(lpstat=_lpstat) -> list[dict]:
    """Printers set up in the system, on macOS and Linux."""
    links = dict(re.findall(r"^device for (\S+): (\S+)", lpstat("-v"), re.M))
    names = dict.fromkeys([*lpstat("-e").split(), *links])
    off = set(re.findall(r"^printer (\S+) disabled", lpstat("-p"), re.M))
    return [
        {
            "kind": "system", "target": n, "name": n.replace("_", " ").strip(),
            "note": "Paused" if n in off else "USB" if links.get(n, "").startswith("usb:") else "Network" if n in links else "",
        }
        for n in names
    ]


def _usb_devices(dev: Path = Path("/dev/usb"), sys_class: Path = Path("/sys/class/usbmisc")) -> list[dict]:
    """USB printers plugged into a Linux computer, even if never set up there."""
    found = []
    for path in sorted(dev.glob("lp*")):
        try:
            info = (sys_class / path.name / "device" / "ieee1284_id").read_text("utf-8", "replace")
        except OSError:
            info = ""
        parts = dict(p.split(":", 1) for p in info.strip().split(";") if ":" in p)
        maker, model = parts.get("MFG") or parts.get("MANUFACTURER", ""), parts.get("MDL") or parts.get("MODEL", "")
        found.append(
            {
                "kind": "device", "target": str(path), "name": f"{maker} {model}".strip() or f"USB printer {path.name}",
                "note": "USB" if os.access(path, os.W_OK) else "USB, no permission",
            }
        )
    return found
