# PyInstaller spec for TermDeck.exe (one folder, no console window).
# One-folder on purpose: a one-file build unpacks into %TEMP%, which is exactly
# what TermDeck's own cleaner empties.
#
#   pyinstaller packaging/windows/termdeck.spec --noconfirm
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]

a = Analysis(
    [str(ROOT / "packaging" / "windows" / "launcher.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "termdeck" / "web" / "static"), "termdeck/web/static")],
    hiddenimports=["keyring.backends.Windows", "winpty",
                   *collect_submodules("termdeck.web"), *collect_submodules("termdeck.cleaner"),
                   *collect_submodules("termdeck.monitor"), *collect_submodules("termdeck.ssh")],
    excludes=["gi", "tkinter", "termdeck.ui", "termdeck.app", "termdeck.window", "pytest",
              "playwright", "PIL"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="TermDeck",
    console=False,
    icon=str(ROOT / "packaging" / "windows" / "termdeck.ico"),
    version=str(ROOT / "packaging" / "windows" / "version_info.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="TermDeck")
