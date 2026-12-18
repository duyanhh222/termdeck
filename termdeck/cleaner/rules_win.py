"""Cleaning rules for Windows. Same contract as rules.py: every rule names fixed
root folders and the engine refuses anything outside them."""

from __future__ import annotations

import os
from pathlib import Path

from termdeck.cleaner.rules import (COMMAND, CONSIDER, SAFE, DockerRule, NodeModulesRule, Rule,
                                    UnityBuildRule, running)


def env_dir(var: str, home: Path, default: str) -> Path:
    """%VAR% for the real user; for a test home, the same layout below that home."""
    if home == Path.home() and os.environ.get(var):
        return Path(os.environ[var])
    return home / default


class WinRule(Rule):
    @property
    def local(self) -> Path:
        return env_dir("LOCALAPPDATA", self.home, "AppData/Local")

    @property
    def roaming(self) -> Path:
        return env_dir("APPDATA", self.home, "AppData/Roaming")

    def dirs(self) -> list[tuple[Path, str]]:
        """(folder, label). Only its contents are removed."""
        return []

    def roots(self):
        return [d for d, _ in self.dirs()]

    def scan(self):
        out = []
        for d, label in self.dirs():
            out += self._dir_item(d, label)
        return out


class WinTempRule(WinRule):
    id, name, level = "wintemp", "File tạm của bạn", SAFE
    description = ("Thư mục Temp của tài khoản. File đang được chương trình dùng sẽ tự bỏ qua.")

    def dirs(self):
        return [(self.local / "Temp", r"%LOCALAPPDATA%\Temp")]


class RecycleBinRule(WinRule):
    id, name, level, method = "recyclebin", "Thùng rác", SAFE, COMMAND
    description = "File bạn đã xoá vào Recycle Bin, trên mọi ổ đĩa."

    @staticmethod
    def query() -> tuple[int, int]:
        """(bytes, items) in the recycle bin of all drives."""
        import ctypes
        from ctypes import wintypes

        class SHQUERYRBINFO(ctypes.Structure):
            _pack_ = 1 if ctypes.sizeof(ctypes.c_void_p) == 4 else 8
            _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_int64),
                        ("i64NumItems", ctypes.c_int64)]
        info = SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(info)
        if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
            return 0, 0
        return int(info.i64Size), int(info.i64NumItems)

    def available(self):
        return os.name == "nt"

    def scan(self):
        size, count = self.query()
        if count <= 0:
            return []
        return [self.item(f"{count} mục trong thùng rác", size,
                          command=["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                   "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"])]


class WinCrashRule(WinRule):
    id, name, level = "wincrash", "Báo cáo lỗi và crash dump", SAFE
    description = "Báo cáo lỗi Windows đã gửi hoặc xếp hàng, và file dump của chương trình bị crash."

    def dirs(self):
        wer = self.local / "Microsoft/Windows/WER"
        return [(wer / "ReportArchive", "Windows Error Reporting: đã gửi"),
                (wer / "ReportQueue", "Windows Error Reporting: đang chờ"),
                (self.local / "CrashDumps", "Crash dump")]


class WinShaderCacheRule(WinRule):
    id, name, level = "shadercache", "Cache shader đồ hoạ", SAFE
    description = "Shader đã biên dịch của DirectX / NVIDIA / AMD; driver tự tạo lại."

    def dirs(self):
        return [(self.local / "D3DSCache", "DirectX"),
                (self.local / "NVIDIA/DXCache", "NVIDIA DXCache"),
                (self.local / "NVIDIA/GLCache", "NVIDIA GLCache"),
                (self.local / "AMD/DxCache", "AMD DxCache")]


class WinPipCacheRule(WinRule):
    id, name, level = "pip", "Cache pip", SAFE
    description = "Gói Python đã tải về; pip tải lại khi cần."

    def dirs(self):
        return [(self.local / "pip/Cache", "pip")]


class WinJsCacheRule(WinRule):
    id, name, level = "jscache", "Cache npm / yarn / pnpm", SAFE
    description = "Gói JavaScript đã tải về; công cụ tải lại khi cần."

    def dirs(self):
        return [(self.local / "npm-cache/_cacache", "npm"),
                (self.local / "Yarn/Cache", "yarn"),
                (self.local / "pnpm-cache", "pnpm cache"),
                (self.local / "pnpm/store", "pnpm store")]


CHROMIUM = {                      # label -> (process name, folder below %LOCALAPPDATA%)
    "Chrome": ("chrome", "Google/Chrome/User Data"),
    "Edge": ("msedge", "Microsoft/Edge/User Data"),
    "Brave": ("brave", "BraveSoftware/Brave-Browser/User Data"),
    "Cốc Cốc": ("browser", "CocCoc/Browser/User Data"),
}
CACHE_DIRS = ("Cache", "Code Cache", "GPUCache")


class WinBrowserCacheRule(WinRule):
    id, name, level = "browser", "Cache trình duyệt", CONSIDER
    description = "Trang web sẽ tải chậm hơn ở lần mở đầu. Không mất mật khẩu, lịch sử, cookie."

    def profiles(self, base: Path) -> list[Path]:
        try:
            return [p for p in base.iterdir()
                    if p.is_dir() and (p.name == "Default" or p.name.startswith("Profile "))]
        except OSError:
            return []

    def found(self) -> list[tuple[Path, str, str]]:
        """(cache folder, label, process name)."""
        out = []
        for label, (proc, rel) in CHROMIUM.items():
            for prof in self.profiles(self.local / rel):
                for c in CACHE_DIRS:
                    out.append((prof / c, f"{label} ({prof.name}): {c}", proc))
        ff = self.local / "Mozilla/Firefox/Profiles"
        try:
            for prof in ff.iterdir():
                out.append((prof / "cache2", f"Firefox ({prof.name})", "firefox"))
        except OSError:
            pass
        return out

    def roots(self):
        return [d for d, _, _ in self.found()]

    def scan(self):
        items = []
        procs = running("chrome", "msedge", "brave", "browser", "firefox")
        for d, label, proc in self.found():
            for it in self._dir_item(d, label):
                if proc in procs:
                    it.checked = False
                    it.disabled_reason = "Trình duyệt đang chạy; đóng trình duyệt rồi quét lại."
                items.append(it)
        return items


class WinDevCacheRule(WinRule):
    id, name, level = "devcache", "Cache công cụ lập trình", CONSIDER
    description = "Gradle, NuGet, VS Code, Unity. Lần build hoặc mở đầu tiên sau đó sẽ chậm hơn."

    def dirs(self):
        return [(self.home / ".gradle/caches", "Gradle"),
                (self.local / "NuGet/v3-cache", "NuGet http cache"),
                (self.roaming / "Code/Cache", "VS Code: Cache"),
                (self.roaming / "Code/CachedData", "VS Code: CachedData"),
                (self.roaming / "Code/logs", "VS Code: log"),
                (self.local / "Unity/cache", "Unity"),
                (self.home / ".cache", r"%USERPROFILE%\.cache")]

    def scan(self):
        items = super().scan()
        for it in items:
            it.checked = False
        return items


WIN_RULES = [RecycleBinRule, WinTempRule, WinCrashRule, WinShaderCacheRule, WinPipCacheRule,
             WinJsCacheRule, WinBrowserCacheRule, WinDevCacheRule, DockerRule, NodeModulesRule,
             UnityBuildRule]
