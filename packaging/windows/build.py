"""Make the Windows installer, on macOS or Linux. Needs uv, and either makensis or Docker.

    uv run --no-project --python 3.12 --with pefile packaging/windows/build.py

It puts the official Python for Windows, the Windows packages and the app in one folder, and packs that with NSIS.
"""

import hashlib
import re
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path

import pefile

PYTHON = "3.12.10"
PYTHON_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
PYSIDE = "6.12.1"
PACKAGES = [f"pyside6-essentials=={PYSIDE}", f"pyside6-addons=={PYSIDE}", "httpx==0.29.0", "keyring==25.7.0",
            "pywin32==312"]

# PySide6 has far more than the app uses. These are kept, with every DLL they need.
MODULES = [
    "QtCore", "QtGui", "QtNetwork", "QtOpenGL", "QtPrintSupport", "QtQml", "QtQuick", "QtQuickControls2",
    "QtSerialPort", "QtSvg", "QtWidgets",
]
PLUGINS = [
    "platforms/qwindows.dll", "tls/*.dll", "networkinformation/*.dll",
    *(f"imageformats/q{kind}.dll" for kind in ("gif", "ico", "jpeg", "svg", "tiff", "webp")),
]
QML = [
    "QtQml", "QtQuick/*", "QtQuick/Window", "QtQuick/Layouts", "QtQuick/Shapes", "QtQuick/Templates",
    "QtQuick/Controls/*", "QtQuick/Controls/Basic", "QtQuick/Controls/impl",
    "QtQuick/Dialogs", "QtCore", "Qt/labs/folderlistmodel",
]

here = Path(__file__).resolve().parent
root = here.parent.parent
work = root / "build" / "windows"
bundle = work / "BaristaPOS"


def imports(file: Path) -> set[str]:
    pe = pefile.PE(str(file), fast_load=True)
    pe.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
    return {e.dll.decode().lower() for e in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])}


def copy(source: Path, target: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def add_python() -> None:
    archive = work / f"python-{PYTHON}.zip"
    if not archive.exists():
        urllib.request.urlretrieve(
            f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip", archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PYTHON_SHA256:
        raise SystemExit(f"{archive} isn't the expected file. Delete it and try again.")
    with zipfile.ZipFile(archive) as z:
        z.extractall(bundle / "python")
    (bundle / "python" / "python312._pth").write_text("python312.zip\n.\n..\\lib\n..\\lib\\win32\n..\\lib\\win32\\lib\n..\\app\n")


def add_packages() -> None:
    packages = work / "packages"
    shutil.rmtree(packages, ignore_errors=True)
    subprocess.run(
        ["uv", "pip", "install", "--quiet", "--target", packages, "--python-platform", "x86_64-pc-windows-msvc",
         "--python-version", "3.12", "--only-binary", ":all:", *PACKAGES], check=True)
    lib = bundle / "lib"
    shutil.copytree(packages, lib, ignore=shutil.ignore_patterns(
        "PySide6", "bin", "__pycache__", "*.pyi", ".lock",
        # Parts of pywin32 that printing doesn't use.
        "pythonwin", "win32com", "win32comext", "adodbapi", "isapi", "Demos", "test", "libs", "include", "*.chm"))
    # Windows looks for DLLs beside python.exe, so win32print finds this one there.
    shutil.copy2(packages / "pywin32_system32" / "pywintypes312.dll", bundle / "python")

    qt, kept = packages / "PySide6", lib / "PySide6"
    for file in [*qt.glob("*.py"), *(qt / f"{m}.pyd" for m in MODULES)]:
        copy(file, kept / file.name)
    copy(qt / "support", kept / "support")  # PySide6 loads this by itself
    for pattern in PLUGINS:
        found = list((qt / "plugins").glob(pattern))
        if not found:
            raise SystemExit(f"PySide6 has no plugin {pattern}")
        for file in found:
            copy(file, kept / file.relative_to(qt))
    for pattern in QML:
        found = [p for p in (qt / "qml").glob(pattern) if "*" not in pattern or p.is_file()]
        if not found:
            raise SystemExit(f"PySide6 has no QML {pattern}")
        for file in found:
            copy(file, kept / file.relative_to(qt))

    for module in MODULES:  # these are imported by name while running, so the DLL check below can't see them
        needs = {n.decode() for n in re.findall(rb"PySide6\.(Qt\w+)", (kept / f"{module}.pyd").read_bytes())}
        if missing := needs - set(MODULES):
            raise SystemExit(f"{module} also needs {', '.join(sorted(missing))}. Add it to MODULES.")

    # Follow what the kept files import, so that nothing is missing on a clean Windows.
    available = {f.name.lower(): f for f in qt.glob("*.dll")}
    waiting = [f for f in kept.rglob("*") if f.suffix in (".dll", ".pyd")]
    while waiting:
        for name in imports(waiting.pop()):
            if name in available and not (kept / available[name].name).exists():
                copy(available[name], kept / available[name].name)
                waiting.append(kept / available[name].name)


def pack(version: str) -> Path:
    output = root / "installers" / "windows" / f"BaristaPOS-Setup-{version}.exe"
    output.parent.mkdir(parents=True, exist_ok=True)
    made = work / output.name
    arguments = [f"-DVERSION={version}", "-DSOURCE=BaristaPOS", f"-DOUTPUT={made.name}", "-NOCD", "installer.nsi"]
    shutil.copy2(here / "installer.nsi", work)
    if shutil.which("makensis"):
        subprocess.run(["makensis", "-V2", *arguments], cwd=work, check=True)
    else:
        script = 'apt-get update -qq && apt-get install -y -qq nsis >/dev/null 2>&1; exec makensis -V2 "$@"'
        subprocess.run(["docker", "run", "--rm", "-v", f"{work}:/work", "-w", "/work", "debian:bookworm-slim",
                        "sh", "-c", script, "sh", *arguments], check=True)
    shutil.move(made, output)
    return output


def main() -> None:
    version = re.search(r'__version__ = "(.+?)"', (root / "src/barista_pos/__init__.py").read_text())[1]
    notes = root / "src/barista_pos/change_log" / f"v{version.split('.')[0]}" / f"v{version.replace('.', '_')}.md"
    if not notes.exists():
        raise SystemExit(f"Write {notes.relative_to(root)} first.")
    shutil.rmtree(bundle, ignore_errors=True)
    bundle.mkdir(parents=True)
    add_python()
    add_packages()
    shutil.copytree(root / "src" / "barista_pos", bundle / "app" / "barista_pos",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("BaristaPOS.pyw", "BaristaPOS.ico"):
        shutil.copy2(here / name, bundle)
    shutil.copy2(root / "LICENSE", bundle / "LICENSE.txt")
    output = pack(version)
    print(f"{output.relative_to(root)}: {output.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
