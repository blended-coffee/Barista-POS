"""What the Barista POS shortcut runs. It has no console, so a failure to start is shown in a message."""

import ctypes
import sys
import traceback
from pathlib import Path


def start() -> int:
    # Without its own id, Windows would group the window under Python in the taskbar.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("org.baristapos.app")

    from PySide6.QtGui import QGuiApplication, QIcon

    from barista_pos.app import main

    app = QGuiApplication(sys.argv[:1])
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("BaristaPOS.ico"))))
    return main()


try:
    code, problem = start(), ""
except SystemExit as e:
    code, problem = e.code, e.code if isinstance(e.code, str) else ""
except Exception:
    code, problem = 1, traceback.format_exc()
if problem:
    ctypes.windll.user32.MessageBoxW(None, problem, "Barista POS couldn't start", 0x10)
raise SystemExit(code)
