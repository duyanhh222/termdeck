# PyInstaller spec for TermDeck.exe (one folder, no console window).
# One-folder on purpose: a one-file build unpacks into %TEMP%, which is exactly
# what TermDeck's own cleaner empties.
#
#   pyinstaller packaging/windows/termdeck.spec --noconfirm
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]

# pywinpty ships its own ConPTY (conpty.dll + OpenConsole.exe). PyInstaller only
# follows DLL imports, so OpenConsole.exe would be left out; conpty.dll then
# falls back to the system console host, which closes the shell right away.
# Keep the whole set together, next to wherever conpty.dll ends up.
import winpty

WINPTY = Path(winpty.__file__).parent
winpty_bins = [(str(f), dest) for f in WINPTY.iterdir()
               if f.suffix.lower() in (".exe", ".dll") for dest in (".", "winpty")]

a = Analysis(
    [str(ROOT / "packaging" / "windows" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=winpty_bins,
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
