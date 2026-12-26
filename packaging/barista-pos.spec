# Build on the system you are building for:  pyinstaller packaging/barista-pos.spec
# The result is the folder dist/BaristaPOS.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

root = Path(SPECPATH).parent
package = root / "src" / "barista_pos"

a = Analysis(
    [str(root / "packaging" / "start.py")],
    pathex=[str(root / "src")],
    datas=[
        (str(package / "ui" / "qml"), "barista_pos/ui/qml"),
        (str(package / "ui" / "fonts"), "barista_pos/ui/fonts"),
        *((str(p), f"barista_pos/change_log/{p.parent.name}") for p in (package / "change_log").glob("v*/*.md")),
        *((str(p), "barista_pos/demo") for p in (package / "demo").glob("*.svg")),
    ],
    # keyring picks the system's password store while running; QtQuick.Dialogs is only named in QML.
    hiddenimports=collect_submodules("keyring.backends") + ["PySide6.QtSvg"],
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineQuick", "PySide6.Qt3DCore", "PySide6.QtCharts"],
)
exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="BaristaPOS",
    console=False,  # on Windows, no black window behind the app
)
app = COLLECT(exe, a.binaries, a.datas, name="BaristaPOS")
if sys.platform == "darwin":
    BUNDLE(app, name="BaristaPOS.app", bundle_identifier="org.baristapos.app")
