"""Where TermDeck keeps its files (XDG base directories)."""

from __future__ import annotations

import os
from pathlib import Path

APP_ID = "com.kiaisoft.termdeck"
REPO = Path(__file__).resolve().parent.parent


WINDOWS = os.name == "nt"


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


def _win(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default) / "TermDeck"


def config_dir() -> Path:
    if WINDOWS and not os.environ.get("XDG_CONFIG_HOME"):
        return _win("APPDATA", "AppData/Roaming")
    return _xdg("XDG_CONFIG_HOME", ".config") / "termdeck"


def state_dir() -> Path:
    if WINDOWS and not os.environ.get("XDG_STATE_HOME"):
        return _win("LOCALAPPDATA", "AppData/Local") / "state"
    return _xdg("XDG_STATE_HOME", ".local/state") / "termdeck"


def runtime_dir() -> Path:
    """Control sockets and askpass tickets. Mode 700, gone at logout."""
    if WINDOWS:
        return ensure(_win("LOCALAPPDATA", "AppData/Local") / "run")
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/termdeck-{os.getuid()}"
    d = Path(base) / "termdeck"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def data_file(name: str) -> Path:
    """A file shipped in data/: from the repo when running from source, else installed."""
    for base in (REPO / "data", Path("/usr/share/termdeck"), Path("/usr/libexec")):
        p = base / name
        if p.exists():
            return p
    return REPO / "data" / name


def ensure(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    return d
