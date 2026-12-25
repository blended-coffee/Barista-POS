"""ESC/POS bytes for printed tickets."""

import textwrap
import unicodedata
from datetime import datetime
from decimal import Decimal

INIT = b"\x1b@\x1bt\x00"  # reset, then code page 437
CUT = b"\n\n\n\n\x1dV\x42\x00"


def encode(text: str) -> bytes:
    """Code page 437, replacing what the printer can't show with the closest letter."""
    out = b""
    for char in text:
        try:
            out += char.encode("cp437")
        except UnicodeEncodeError:
            plain = unicodedata.normalize("NFKD", char).encode("ascii", "ignore")
            out += plain or b"?"
    # Control characters in a name must not become printer commands.
    return bytes(b if b >= 32 else 32 for b in out)


def _text(text: str, width: int, size: int = 0, bold: bool = False) -> bytes:
    columns = width // (2 if size & 0x10 else 1)
    lines = textwrap.wrap(text, columns) or [""]
    body = b"\n".join(encode(line) for line in lines)
    return b"\x1d!" + bytes([size]) + b"\x1bE" + bytes([bold]) + body + b"\n"


def kitchen_ticket(
    heading: str, server: str, changes: list[tuple[str, Decimal]], when: datetime, width: int = 42
) -> bytes:
    """Changes are (item name, quantity); a negative quantity is a void."""
    big, tall = 0x11, 0x01
    out = INIT + _text(heading, width, big, True)
    out += _text(f"Server {server}   {when:%H:%M}", width) + _text("-" * width, width)
    for name, qty in changes:
        amount = f"{abs(qty).normalize():f}"
        out += _text(f"VOID {amount} x {name}" if qty < 0 else f"{amount} x {name}", width, tall if qty > 0 else big, True)
    return out + CUT
