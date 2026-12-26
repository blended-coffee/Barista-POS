"""The version is set once; everything that repeats it must agree."""

import re
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QMetaObject, QObject
from PySide6.QtTest import QTest

from barista_pos import __version__, change_log
from barista_pos.change_log import changes, path
from barista_pos.db import Database
from test_hospitality_ui import find, press, reveal
from test_ui import register, running, scan

ROOT = Path(__file__).parents[1]


def test_change_log_and_readme_have_this_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    assert changes()[0]["version"] == __version__
    for change in changes():
        assert re.match(rf"## Version {re.escape(change['version'])}\n\nReleased \d{{4}}-\d\d-\d\d\.\n", change["text"])
    assert set(re.findall(r"BaristaPOS-Setup-([\d.]+)\.exe", (ROOT / "README.md").read_text("utf-8"))) == {__version__}


def test_changes_are_chosen_by_number(tmp_path, monkeypatch):
    monkeypatch.setattr(change_log, "HERE", tmp_path)
    for version in ("0.2.0", "0.9.1", "0.10.0", "1.0.0"):
        path(version).parent.mkdir(exist_ok=True)
        path(version).write_text(version)
    assert [c["text"] for c in changes(after="0.2.0", upto="0.10.0")] == ["0.10.0", "0.9.1"]


def forget(folder):
    """As it is after updating from 0.1.0."""
    db = Database(folder / "pos.db")
    with db.conn:
        db.conn.execute("DELETE FROM meta WHERE key = 'seen_version'")
    db.close()


def test_whats_new_is_shown_once_after_an_update(tmp_path):
    register(tmp_path, cashier="Ana")
    forget(tmp_path)
    with running(tmp_path, demo=True) as (backend, window, _):
        dialog = window.findChild(QObject, "whatsNew")
        assert dialog.property("opened") and [e["version"] for e in backend.news()] == [
            c["version"] for c in changes(after="0.1.0")]
        scan(window, "4800000000001")  # nothing is sold behind it
        assert not backend.cart.lines
        press(window, "Close")
        QTest.qWait(250)
        assert not dialog.property("visible") and backend.news() == []
    with running(tmp_path, demo=True) as (backend, window, _):
        dialog = window.findChild(QObject, "whatsNew")
        assert not dialog.property("visible")
        press(window, "Setup")
        reveal(window, find(window.contentItem(), text="What's new") or window.findChild(QObject, "setupScreen"))
        press(window, "What's new")
        QTest.qWait(250)
        assert dialog.property("opened") and len(backend.changeLog()) == len(changes())
        QMetaObject.invokeMethod(dialog, "showUpdate")  # leaves the list that is open alone
        shown = dialog.property("entries")
        assert len(shown.toVariant() if hasattr(shown, "toVariant") else shown) == len(changes())


def test_whats_new_is_not_shown_on_a_new_installation(tmp_path):
    with running(tmp_path, demo=True) as (_, window, _messages):
        assert not window.findChild(QObject, "whatsNew").property("visible")


def test_whats_new_waits_for_an_interrupted_payment(tmp_path):
    register(tmp_path, cashier="Ana")
    with running(tmp_path, demo=True) as (backend, window, _):
        scan(window, "4800000000001")
        backend.pay.start()
        backend.pay.take("Card", "5", "123456")
    forget(tmp_path)
    with running(tmp_path, demo=True) as (backend, window, _):
        assert backend.pay.state["active"] and not window.findChild(QObject, "whatsNew").property("visible")
        assert backend.news()  # still to be told


def test_version_option():
    done = subprocess.run(
        [sys.executable, "-c", "from barista_pos.app import main; main()", "--version"],
        capture_output=True, text=True, cwd=ROOT / "src", timeout=60)
    assert done.stdout.strip() == f"Barista POS {__version__}"
