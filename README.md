# Barista POS

Offline desktop point of sale, in Python, for retail and hospitality. It can get items and prices
from ERPNext v15 or v16, or run without ERPNext on data you enter yourself.

**Status: works, but not yet tried with real equipment or a live ERPNext site.** Try both before using
it in a shop. There is no driver for a payment terminal yet, and no refunds, discounts or split bills.

## What works

- **Retail:** search or scan items, cart, offline tax totals.
- **Hospitality:** tables by area, servers, Dine in and To Go, orders held open, kitchen tickets with voids.
- **Payment:** cash with change, cards, mobile payments, and gift certificates, in any mix,
  including several cards on one sale.
- **Receipts** on an ESC/POS printer, which also opens the cash drawer for cash sales.
- **Customer screen:** a second display with the items, total, what is left to pay and the change.
- **Orders screen:** filter finished sales, reprint, save them as JSON, send them to ERPNext.
- **Data screen:** add items, groups, payment modes, cashiers (with an optional PIN), servers, areas and tables by hand.
- **Get items** from ERPNext, which keeps hand-added items.

Light or dark follows the computer unless you choose one, with the sun or moon button or in Setup.

Each start lists the registers on this computer. Choose one, then a cashier. If there are none yet,
create one with a name, code, industry and shop details. A register holds its own setup and is saved
in the local database. Items, cashiers, servers and tables are shared by all registers on the computer.

Taxes are added in Setup: a name, a rate, and whether prices already include it. There are none until
you add one. After **Get items**, the taxes in the POS Profile are used instead.

Open tables are stored on one computer and aren't shared with others.

## Install on Windows

1. Download [`installers/windows/BaristaPOS-Setup-0.2.0.exe`](installers/windows/BaristaPOS-Setup-0.2.0.exe).
2. Open it and follow the steps. It needs 64-bit Windows 10 or later, but not Python or an administrator.
3. Open **Barista POS** from the desktop or the Start menu. **Barista POS Demo** in the Start menu has sample items.

The installer isn't signed, so Windows may say it protected your PC. Choose **More info > Run anyway**.
It hasn't been tried on a Windows computer yet.

To update, close the app and run the newer installer. To remove it, use **Settings > Apps**. Both keep your
registers and sales, which are in `%LOCALAPPDATA%\BaristaPOS`.

## Run

This runs it from the source code, on any system.

```
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/barista-pos --demo    # sample items, no ERPNext needed; keeps its own separate data
.venv/bin/barista-pos --reset-demo    # deletes the demo's data and starts it again
.venv/bin/barista-pos
```

On Windows the commands are in `.venv\Scripts\`.

## Connect to ERPNext

In ERPNext, open a user and generate an API key and secret. The user needs the roles
**Accounts User** and **Sales Master Manager** (Item Price is only readable with the latter).
Enter them in Setup, choose a POS Profile, then press **Get items**. The secret is stored in the
operating system's password store.

## Send sales to ERPNext

In **Orders**, choose the dates and press **Send to ERPNext**. Every sale shown that hasn't been sent
becomes a Sales Invoice with *Include Payment* ticked, dated when it was sold.

- They arrive as drafts. Setup can submit them instead; only those whose total matches are submitted.
- The receipt number, table, server, cashier and approval codes go in **Remarks**. Don't remove the
  start or end of that text on drafts: it is how the app avoids sending a sale twice.
- A sale is held back, with the reason, if it has an item that isn't in ERPNext.
- If the connection drops while sending, wait 5 minutes and send again. Nothing is doubled.
- Give each register its own code, also across computers.

**Save JSON** writes the same sales to a file, whether or not they were sent.

## Payments

Add or change payment modes in **Data > Payments**. After **Get items**, the POS Profile's modes are used
and the others are switched off. ERPNext has no gift certificate type, so choose *Gift certificate* there for
your own; names containing "Gift" or "GC" are recognised.

A gift certificate needs its number, and each number works once. That is only checked on this
computer, and the app doesn't know which numbers you issued or what they are worth. If it is worth more
than the sale, the rest is lost and not given as change.

If the app or computer stops during a payment, choose the register again: the payment opens where it
was. Card payments are never charged again automatically.

To add a terminal, write a driver in `src/barista_pos/hardware/terminal.py`. It needs the bank's or
maker's protocol document.

A cashier's PIN only confirms who is selling. It doesn't lock Setup or Data.

## Printers

The receipt printer and the kitchen printer are set separately in Setup. Each can be a receipt printer
(ESC/POS) or an office printer such as an inkjet or laser:

- Setup lists the printers on this computer: those installed in Windows, macOS or Linux, and on Linux also
  USB printers that are plugged in but not installed. Press **Look again** after connecting one.
- On Windows, install the printer's driver first, or it won't be listed.
- On Linux, a USB printer marked *no permission* needs the user to be in the `lp` group.
- **Office printer** prints each ticket on a full A4 or Letter sheet through the printer's own driver, so it must
  be installed. The app guesses this from the printer's name; check it in Setup and press **Print test**.
- For a network printer that isn't installed, enter its address, such as `192.168.1.50` (port 9100
  unless you add another).

The cash drawer plugs into the receipt printer; an office printer can't open one. Receipt printers get
Western characters only (code page 437): others print as `?`, and amounts have no currency symbol.

## Customer screen

Connect a second display, set the computer to extend rather than mirror, and choose it in Setup. *In a window*
shows the same thing in a window you can move, for trying it out. If the display is unplugged the app keeps
working, and the customer screen returns when it is connected again.

To advertise on it, turn on **Show an advertisement or promo** in Setup and add one or more pictures. The total
then moves to the top left with the items below it, and the pictures fill the right side, also between sales.
On an upright screen they are below the items. Several pictures take turns, 8 seconds each.

Make the pictures the size shown in Setup, which depends on the display:

| Display | Best picture size |
|---|---|
| 1920 × 1080 | 1114 × 1080 pixels |
| 1366 × 768 | 792 × 768 pixels |
| 1080 × 1920, upright | 1080 × 806 pixels |

Other sizes are shown whole, with empty space around them.

## Scanners

Scanners that type like a keyboard need no setup. For one on a serial port, choose the port in Setup
(9600 baud). On Linux the user must be in the `dialout` group.

## Build

Run this on each system you want to build for. It creates the folder `dist/BaristaPOS`, which runs
without Python. So far it has only been built on macOS.

```
uv pip install --python .venv/bin/python -e ".[build]"
.venv/bin/pyinstaller packaging/barista-pos.spec
```

### Windows installer

This makes the installer in `installers/windows/`, on macOS or Linux. It needs uv, and either NSIS (`makensis`)
or Docker.

```
uv run --no-project --python 3.12 --with pefile packaging/windows/build.py
```

## Release a version

Changes are listed in the [change log](src/barista_pos/change_log), one file per version. Versions are numbered `major.minor.patch`: raise **patch** for
fixes and **minor** for new features. Until 1.0.0, a minor version may also change how existing things work.

1. While working, list each change in a file for the next version, such as `src/barista_pos/change_log/v0/v0_3_0.md`.
   Shop staff read it in the app after they update. It isn't shown before the app has that version.
2. Set the new number in `src/barista_pos/__init__.py`. The app, the package and the installer all use it.
3. Put the date in the file.
4. Change the file name under *Install on Windows* above.
5. Run the tests, which check that these agree, then make the Windows installer.
6. Commit, then tag it: `git tag -a v0.2.0 -m "Barista POS 0.2.0"` and `git push origin main v0.2.0`.

## Test

```
.venv/bin/python -m pytest
.venv/bin/python tests/screenshots.py some-folder
```

## License

[MIT](LICENSE). The libraries it uses keep their own licenses: Qt and PySide6 are LGPL, and the Inter font is
under the SIL Open Font License.
