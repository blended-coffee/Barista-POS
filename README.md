# Barista POS

Offline desktop point of sale, in Python, for retail and hospitality. It can get items and prices
from ERPNext v15 or v16, or run without ERPNext on data you enter yourself.

**Status: in progress.** Not built yet: payment, customer receipts and cash drawer, sending sales to
ERPNext, and the payment terminal. Orders can be taken and held, but not paid.

## What works

- **Retail:** search or scan items, cart, offline tax totals.
- **Hospitality:** tables by area, servers, Dine in and To Go, orders held open, kitchen tickets with voids.
- **Data screen:** add items, groups, cashiers, servers, areas and tables by hand.
- **Get items** from ERPNext, which keeps hand-added items.

Each start lists the registers on this computer. Choose one, then a cashier. If there are none yet,
create one with a name, code, industry and shop details. A register holds its own setup and is saved
in the local database. Items, cashiers, servers and tables are shared by all registers on the computer.

Taxes are added in Setup: a name, a rate, and whether prices already include it. There are none until
you add one. After **Get items**, the taxes in the POS Profile are used instead.

Open tables are stored on one computer and aren't shared with others.

## Run

```
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/barista-pos --demo    # sample items, no ERPNext needed
.venv/bin/barista-pos
```

On Windows the commands are in `.venv\Scripts\`.

## Connect to ERPNext

In ERPNext, open a user and generate an API key and secret. The user needs the roles
**Accounts User** and **Sales Master Manager** (Item Price is only readable with the latter).
Enter them in Setup, choose a POS Profile, then press **Get items**. The secret is stored in the
operating system's password store.

## Kitchen printer

Any ESC/POS printer, chosen in Setup when Hospitality is on:

- **Network:** its address, such as `192.168.1.50` (port 9100 unless you add another).
- **Installed printer:** its name in Windows, or its CUPS queue name on Linux.
- **Linux USB:** its device, such as `/dev/usb/lp0`. The user must be in the `lp` group.

Tickets use Western characters only (code page 437); others print as `?`.

## Test

```
.venv/bin/python -m pytest
.venv/bin/python tests/screenshots.py some-folder
```
