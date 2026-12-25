"""Sends tickets to a receipt, kitchen or office printer."""

import socket
import subprocess
import sys

from .find_printers import only_takes_pages, stuck_jobs
from .tickets import Page


class PrinterError(Exception):
    """Message is shown to the user."""


def send(kind: str, target: str, data: bytes | Page, timeout: float = 5) -> None:
    """Print, or raise PrinterError. Success means the printer or its queue accepted the data."""
    if not target:
        raise PrinterError("Enter the printer's name or address in Setup.")
    if kind == "system" and sys.platform != "win32":
        _check_queue(target, data)
    try:
        if isinstance(data, Page):
            if kind != "system":
                raise PrinterError("An office printer has to be installed on this computer first.")
            from .pages import print_page

            print_page(target, data)
        elif kind == "network":
            _network(target, data, timeout)
        elif kind == "device":
            with open(target, "wb", buffering=0) as device:
                view = memoryview(data)
                while view:
                    view = view[device.write(view) :]
        elif kind == "system" and sys.platform == "win32":
            _windows(target, data)
        elif kind == "system":
            subprocess.run(
                ["lp", "-d", target, "-o", "raw"], input=data, check=True, capture_output=True, timeout=15
            )
        else:
            raise PrinterError("Choose how the printer is connected in Setup.")
    except TimeoutError:
        raise PrinterError(f"The printer at {target} didn't answer. Check that it's on.") from None
    except subprocess.TimeoutExpired:
        raise PrinterError(f"The print queue for {target} didn't answer.") from None
    except subprocess.CalledProcessError as e:
        raise PrinterError(e.stderr.decode(errors="replace").strip() or f"Couldn't print to {target}.") from None
    except OSError as e:
        raise PrinterError(f"Couldn't print to {target}: {e.strerror or e}.") from None


def _check_queue(target: str, data: bytes | Page) -> None:
    """The system accepts jobs that will never print, so look first. Nothing has been sent yet."""
    if not isinstance(data, Page) and only_takes_pages(target):
        raise PrinterError("This is an office printer. Choose Office printer under its name in Setup.")
    if waiting := stuck_jobs(target):
        jobs = "an older job is" if waiting == 1 else f"{waiting} older jobs are"
        raise PrinterError(f"Nothing was sent, because {jobs} stuck on this printer. Clear its queue on this computer, then print again.")


def _network(target: str, data: bytes, timeout: float) -> None:
    host, _, port = target.partition(":")
    if port and not port.isdigit():
        raise PrinterError("Enter the printer address like 192.168.1.50 or 192.168.1.50:9100.")
    with socket.create_connection((host.strip(), int(port or 9100)), timeout=timeout) as s:
        s.sendall(data)
        s.shutdown(socket.SHUT_WR)


def _windows(name: str, data: bytes) -> None:
    import pywintypes
    import win32print

    try:
        printer = win32print.OpenPrinter(name)
        try:
            win32print.StartDocPrinter(printer, 1, ("Barista POS", None, "RAW"))
            win32print.StartPagePrinter(printer)
            win32print.WritePrinter(printer, data)
            win32print.EndPagePrinter(printer)
            win32print.EndDocPrinter(printer)
        finally:
            win32print.ClosePrinter(printer)
    except pywintypes.error as e:
        raise PrinterError(f"Couldn't print to {name}: {e.strerror}") from None
