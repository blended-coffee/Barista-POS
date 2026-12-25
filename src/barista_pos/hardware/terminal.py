"""Payment terminals.

A driver has one method, charge(), which blocks until the terminal answers. It must return
"unknown" whenever the customer might have been charged: no answer, a dropped line, a garbled
reply. The app then asks the cashier to look at the terminal, and never charges again by itself.

There is no driver for a real terminal yet: each bank has its own protocol. Until then, charge
the card on the terminal and type its approval code.
"""

import time
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class Result:
    status: str  # approved, declined or unknown
    reference: str = ""
    message: str = ""


class Simulator:
    """For the demo. Totals ending in .01 are declined and .02 never answer."""

    delay = 1.5

    def charge(self, amount: Decimal, reference: str) -> Result:
        time.sleep(self.delay)
        cents = amount % 1
        if cents == Decimal("0.01"):
            return Result("declined", message="The card was declined.")
        if cents == Decimal("0.02"):
            return Result("unknown", message="The terminal didn't answer.")
        return Result("approved", f"SIM{int(amount * 100) % 1_000_000:06d}")


DRIVERS = {"simulator": Simulator}
