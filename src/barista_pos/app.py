import argparse
import shutil
import sys
from pathlib import Path

import shiboken6
from PySide6.QtCore import QThreadPool
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from . import __version__
from .config import data_dir
from .ui.backend import Backend

UI = Path(__file__).parent / "ui"


def build(folder: Path, demo: bool = False):
    """Create the app, backend and loaded window."""
    app = QGuiApplication.instance()
    if not app:
        app = QGuiApplication(sys.argv[:1])
    if QQuickStyle.name() != "Basic":  # it can only be set before the first window
        QQuickStyle.setStyle("Basic")
    app.setApplicationName("Barista POS")
    app.setApplicationVersion(__version__)
    for font in sorted((UI / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(font))
    app.setFont(QFont("Inter"))
    backend = Backend(folder, demo)
    if demo:
        from .demo import load

        if not backend.db.count_items():
            load(backend.db, backend.images)
        if not backend.registers:
            backend.createRegister("Demo register", "DEMO", "retail", "Demo Shop", "₱")
            backend.leaveRegister()  # start at the list, like the real app
        backend.reload_catalog()
    app.installEventFilter(backend)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(str(UI / "qml" / "Main.qml"))
    if not engine.rootObjects():
        raise SystemExit("The window couldn't be loaded.")
    return app, backend, engine


def run(folder: Path, demo: bool = False) -> int:
    app, backend, engine = build(folder, demo)
    code = app.exec()
    close(app, backend, engine)
    return code


def close(app, backend, engine) -> None:
    """Take the window down before the backend it is bound to."""
    QThreadPool.globalInstance().waitForDone()
    for pool in (backend.floor.printers, backend.sales.printers, backend.pay.terminals, backend.kitchen.pool):
        pool.waitForDone()
    app.processEvents()  # let finished tickets and card payments be recorded
    app.removeEventFilter(backend)
    for window in engine.rootObjects():
        shiboken6.delete(window)
    shiboken6.delete(engine)
    backend.db.close()


def main() -> int:
    parser = argparse.ArgumentParser(prog="barista-pos")
    parser.add_argument("--version", action="version", version=f"Barista POS {__version__}")
    parser.add_argument("--demo", action="store_true", help="try the app with sample items, kept apart from your own data")
    parser.add_argument("--reset-demo", action="store_true", help="start the demo again from nothing")
    args = parser.parse_args()
    if args.demo or args.reset_demo:
        folder = data_dir() / "demo"
        if args.reset_demo:
            shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(exist_ok=True)
        return run(folder, demo=True)
    return run(data_dir())


if __name__ == "__main__":
    sys.exit(main())
