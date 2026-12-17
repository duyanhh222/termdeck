"""User settings (~/.config/termdeck/config.toml) and window state."""

from __future__ import annotations

import copy
import json
import os
import tomllib
from typing import Any

from termdeck import paths, tomlw

DEFAULTS: dict[str, dict[str, Any]] = {
    "appearance": {
        "theme": "midnight",            # see termdeck/ui/themes.py
        "accent": "",                   # "" = theme accent, else #rrggbb
        "tab_layout": "vertical",       # vertical (list on the left) | horizontal
        "color_scheme": "system",       # system | light | dark (theme "adwaita" only)
        "palette": "auto",
        "font": "",                     # empty = system monospace
        "font_size": 12,
        "panel_position": "right",      # right | bottom
        "show_statusbar": True,
    },
    "terminal": {
        "shell": "",                    # empty = $SHELL
        "scrollback": 10000,
        "copy_on_select": False,
        "confirm_multiline_paste": True,
        "notify_long_commands": True,
        "long_command_seconds": 30,
        "shell_hook": True,
        "inline_ime": True,             # type IME preedit straight into the terminal
    },
    "monitor": {
        "interval": 2,
        "cpu_per_core": True,           # 100% = one core (like top)
        "alert_ram_gb": 2.0,
        "alert_cpu_percent": 80,
        "alert_cpu_seconds": 30,
        "alert_disk_free_percent": 10,
    },
    "cleaner": {
        "journal_days": 7,
        "cache_old_days": 30,
        "idle_hours": 6,
        "idle_ram_mb": 150,
        "ignore": [],
        "project_root": "",             # empty = home
    },
    "ssh": {
        "auto_open_files": True,
        "follow_terminal": True,
        "download_dir": "",             # empty = ~/Downloads
        "parallel": 2,
        "persist_minutes": 10,
        "double_click": "download",     # download | edit
        "capture_typed_hosts": True,
        "ask_save_host": True,
        "click_connected": "switch",    # switch | new
        "allow_keyring": True,
    },
}


class Config:
    def __init__(self, path=None):
        self.path = path or paths.config_dir() / "config.toml"
        self.data = copy.deepcopy(DEFAULTS)
        self._listeners: list = []
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, "rb") as f:
                user = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            return
        for section, values in user.items():
            if section in self.data and isinstance(values, dict):
                for k, v in values.items():
                    if k in self.data[section]:
                        self.data[section][k] = v

    def save(self) -> None:
        paths.ensure(self.path.parent)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(tomlw.dumps(self.data))
        os.replace(tmp, self.path)

    def get(self, section: str, key: str) -> Any:
        return self.data[section][key]

    def set(self, section: str, key: str, value: Any) -> None:
        if self.data[section][key] == value:
            return
        self.data[section][key] = value
        self.save()
        for cb in list(self._listeners):
            cb(section, key, value)

    def connect(self, callback) -> None:
        self._listeners.append(callback)

    def download_dir(self) -> str:
        return self.get("ssh", "download_dir") or os.path.join(os.path.expanduser("~"), "Downloads")


class WindowState:
    """Size, panel widths and which panels are open; saved on exit."""

    DEFAULTS = {"width": 1240, "height": 750, "maximized": False, "panel_visible": True,
                "panel_width": 460, "panel_page": "monitor", "left_visible": True,
                "hosts_width": 260}

    def __init__(self):
        self.path = paths.state_dir() / "window.json"
        self.data = dict(self.DEFAULTS)
        try:
            self.data.update(json.loads(self.path.read_text()))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        paths.ensure(self.path.parent)
        self.path.write_text(json.dumps(self.data, indent=1))
