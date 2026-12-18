"""Hard-coded cleaning rules (PLAN 8.2). Each rule names fixed root paths;
the engine refuses anything that does not resolve to a path strictly inside
one of them. Users cannot add patterns.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil

SAFE, CONSIDER, MANUAL = "safe", "consider", "manual"
LEVEL_LABEL = {SAFE: "An toàn", CONSIDER: "Cân nhắc", MANUAL: "Chọn tay"}
LEVEL_HINT = {
    SAFE: "Hệ thống hoặc công cụ tự tạo lại khi cần. Xoá không mất dữ liệu.",
    CONSIDER: "Không mất dữ liệu nhưng có hệ quả: tải lại, đăng nhập lại, lần chạy đầu chậm hơn.",
    MANUAL: "Có thể chứa thứ bạn còn cần. Hãy mở ra và tick từng mục.",
}

# Methods
DELETE = "delete"        # remove the path (or only its contents when Item.contents_only)
TRASH = "trash"          # move to the trash
HELPER = "helper"        # pkexec termdeck-helper <fixed subcommand>
COMMAND = "command"      # a fixed command run as the user (docker prune...)

HOME = Path.home()
WINDOWS = os.name == "nt"
UID = os.getuid() if hasattr(os, "getuid") else -1


def st_size_on_disk(st) -> int:
    """Windows has no st_blocks; the file length stands in for the on-disk size."""
    blocks = getattr(st, "st_blocks", None)
    return st.st_size if blocks is None else blocks * 512


@dataclass
class Item:
    rule_id: str
    label: str
    size: int
    path: str | None = None
    contents_only: bool = False
    detail: str = ""
    checked: bool = False
    disabled_reason: str = ""
    command: list[str] = field(default_factory=list)   # COMMAND rules
    helper: list[str] = field(default_factory=list)    # HELPER rules: subcommand + args
    mtime: float = 0.0


def du(path: str | Path, follow: bool = False) -> int:
    """Real on-disk size of a tree, never crossing filesystems or following links."""
    total = 0
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not os.path.isdir(path) or os.path.islink(path):
        return st_size_on_disk(st)
    dev = st.st_dev
    stack = [str(path)]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        s = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    total += st_size_on_disk(s)
                    if e.is_dir(follow_symlinks=False) and (WINDOWS or s.st_dev == dev):
                        stack.append(e.path)
        except OSError:
            continue
    return total


def newest_mtime(path: str | Path, limit: int = 20000) -> float:
    """Newest mtime in a tree (bounded walk); used for 'not touched for N days'."""
    try:
        newest = os.lstat(path).st_mtime
    except OSError:
        return 0.0
    if not os.path.isdir(path) or os.path.islink(path):
        return newest
    stack, n = [str(path)], 0
    while stack and n < limit:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    n += 1
                    try:
                        s = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    newest = max(newest, s.st_mtime)
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
        except OSError:
            continue
    return newest


def running(*names: str) -> list[str]:
    found = set()
    for p in psutil.process_iter(["name"]):
        n = (p.info["name"] or "").lower()
        for want in names:
            if n == want or n.startswith(want):
                found.add(want)
    return sorted(found)


def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


class Rule:
    id = ""
    name = ""
    level = SAFE
    admin = False
    method = DELETE
    description = ""
    consequence = ""
    group_check = True          # MANUAL rules have no group-level checkbox

    def __init__(self, settings: dict | None = None, home: Path = HOME):
        self.settings = settings or {}
        self.home = Path(home)

    def roots(self) -> list[Path]:
        return []

    def available(self) -> bool:
        return True

    def scan(self) -> list[Item]:
        return []

    def method_label(self) -> str:
        return {DELETE: "Xoá hẳn", TRASH: "Vào thùng rác", HELPER: "Cần mật khẩu",
                COMMAND: "Chạy lệnh dọn"}[self.method]

    def item(self, label, size, **kw) -> Item:
        kw.setdefault("checked", self.level == SAFE)
        return Item(self.id, label, size, **kw)

    def _dir_item(self, path: Path, label: str | None = None, contents_only=True) -> list[Item]:
        if not path.is_dir() or path.is_symlink():
            return []
        size = du(path)
        if size <= 0:
            return []
        return [self.item(label or str(path), size, path=str(path),
                          contents_only=contents_only)]


# ---------------------------------------------------------------- An toàn ----

class TrashRule(Rule):
    id, name, level, method = "trash", "Thùng rác", SAFE, DELETE
    description = "File bạn đã chuyển vào thùng rác."

    def trash_dirs(self) -> list[Path]:
        dirs = [self.home / ".local/share/Trash"]
        for p in psutil.disk_partitions(all=False):
            d = Path(p.mountpoint) / f".Trash-{UID}"
            if d.is_dir():
                dirs.append(d)
        return dirs

    def roots(self):
        return self.trash_dirs()

    def scan(self):
        items = []
        for d in self.trash_dirs():
            for sub in ("files", "info", "expunged"):
                p = d / sub
                if p.is_dir() and not p.is_symlink():
                    size = du(p) - st_size_on_disk(os.lstat(p))
                    if size > 0 or any(p.iterdir()):
                        items.append(self.item(str(p), max(size, 0), path=str(p),
                                               contents_only=True))
        return items


class ThumbnailRule(Rule):
    id, name, level = "thumbnails", "Thumbnail cache", SAFE
    description = "Ảnh thu nhỏ Nautilus tạo ra; sẽ tự tạo lại khi cần."

    def roots(self):
        return [self.home / ".cache/thumbnails"]

    def scan(self):
        return self._dir_item(self.roots()[0])


class PipCacheRule(Rule):
    id, name, level = "pip", "Cache pip", SAFE
    description = "Gói Python đã tải về; pip tải lại khi cần."

    def roots(self):
        return [self.home / ".cache/pip"]

    def scan(self):
        return self._dir_item(self.roots()[0])


class JsCacheRule(Rule):
    id, name, level = "jscache", "Cache npm / yarn / pnpm", SAFE
    description = "Gói JavaScript đã tải về; công cụ tải lại khi cần."

    def roots(self):
        return [self.home / ".npm/_cacache", self.home / ".cache/yarn",
                self.home / ".local/share/pnpm/store", self.home / ".cache/pnpm"]

    def scan(self):
        out = []
        for r in self.roots():
            out += self._dir_item(r)
        return out


class TmpRule(Rule):
    id, name, level = "tmp", "File tạm cũ", SAFE
    description = "File của bạn trong /tmp, /var/tmp không đụng tới hơn 7 ngày và không tiến trình nào đang mở."
    DAYS = 7
    SKIP = re.compile(r"^(\.X\d|\.ICE|\.font|systemd-private|snap-private|tmux-|ssh-|"
                      r"pulse-|\.XIM|\.Test|termdeck|gdm|dbus|vscode|pyright|"
                      r"jetbrains|\.org\.chromium|mozilla_)")

    def roots(self):
        return [Path("/tmp"), Path("/var/tmp")]

    @staticmethod
    def open_paths() -> set[str]:
        """Paths currently open by any of our processes."""
        out = set()
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            fd_dir = f"/proc/{pid}/fd"
            try:
                for fd in os.listdir(fd_dir):
                    try:
                        out.add(os.readlink(f"{fd_dir}/{fd}"))
                    except OSError:
                        pass
                out.add(os.readlink(f"/proc/{pid}/cwd"))
            except OSError:
                continue
        return out

    def scan(self):
        cutoff = time.time() - self.DAYS * 86400
        opened = self.open_paths()
        items = []
        for root in self.roots():
            try:
                entries = list(os.scandir(root))
            except OSError:
                continue
            for e in entries:
                if self.SKIP.match(e.name):
                    continue
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if st.st_uid != UID or not (e.is_file(follow_symlinks=False) or
                                            e.is_dir(follow_symlinks=False)):
                    continue
                if newest_mtime(e.path) > cutoff or st.st_atime > cutoff:
                    continue
                prefix = e.path.rstrip("/") + "/"
                if any(o == e.path or o.startswith(prefix) for o in opened):
                    continue
                items.append(self.item(e.path, du(e.path), path=e.path,
                                       mtime=st.st_mtime))
        return items


class AptCacheRule(Rule):
    id, name, level, admin, method = "apt-cache", "APT cache", SAFE, True, HELPER
    description = "File .deb đã tải khi cài/cập nhật gói. Chạy apt-get clean."

    def available(self):
        return have("apt-get")

    def scan(self):
        d = Path("/var/cache/apt/archives")
        size = sum(du(p) for p in d.glob("*.deb"))
        size += sum(du(p) for p in (d / "partial").glob("*")) if (d / "partial").is_dir() else 0
        if size <= 0:
            return []
        return [self.item(str(d / "*.deb"), size, helper=["apt-clean"])]


class AptAutoremoveRule(Rule):
    id, name, level, admin, method = "apt-autoremove", "Gói không còn cần", SAFE, True, HELPER
    description = ("Gói cài kèm mà không còn gói nào dùng (apt-get autoremove). "
                   "APT luôn giữ kernel đang chạy và bản trước đó.")

    def available(self):
        return have("apt-get") and have("dpkg-query")

    def scan(self):
        try:
            out = subprocess.run(["apt-get", "-s", "autoremove"], capture_output=True, text=True,
                                 timeout=60, env=dict(os.environ, LC_ALL="C")).stdout
        except (OSError, subprocess.TimeoutExpired):
            return []
        running_kernel = os.uname().release
        pkgs = [m.group(1) for m in re.finditer(r"^Remv (\S+)", out, re.M)]
        pkgs = [p for p in pkgs if running_kernel not in p]
        if not pkgs:
            return []
        sizes = {}
        try:
            q = subprocess.run(["dpkg-query", "-W", "-f=${Package} ${Installed-Size}\n", *pkgs],
                               capture_output=True, text=True, timeout=30).stdout
            for line in q.splitlines():
                name, _, kb = line.partition(" ")
                sizes[name] = int(kb or 0) * 1024
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
        total = sum(sizes.values())
        detail = ", ".join(pkgs[:6]) + (f" và {len(pkgs) - 6} gói khác" if len(pkgs) > 6 else "")
        return [self.item(f"{len(pkgs)} gói", total, detail=detail, helper=["apt-autoremove"])]


class JournalRule(Rule):
    id, name, level, admin, method = "journal", "Journal log cũ", SAFE, True, HELPER
    description = "Nhật ký hệ thống cũ hơn số ngày cài đặt (mặc định 7)."

    def available(self):
        return have("journalctl")

    def days(self) -> int:
        return int(self.settings.get("journal_days", 7))

    def scan(self):
        cutoff = time.time() - self.days() * 86400
        old = 0
        readable = False
        for f in Path("/var/log/journal").glob("*/*.journal"):
            try:
                st = f.stat()
                readable = True
            except OSError:
                continue
            if st.st_mtime < cutoff and "@" in f.name:
                old += st.st_blocks * 512
        if not readable:
            try:
                out = subprocess.run(["journalctl", "--disk-usage"], capture_output=True,
                                     text=True, timeout=20).stdout
                m = re.search(r"([\d.]+)([KMGT])", out)
                if m:
                    old = int(float(m.group(1)) * 1024 ** " KMGT".index(m.group(2)) * 0.5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if old <= 0:
            return []
        return [self.item(f"Cũ hơn {self.days()} ngày", old,
                          helper=["journal-vacuum", str(self.days())])]


class CrashRule(Rule):
    id, name, level, admin, method = "crash", "Báo cáo crash", SAFE, True, HELPER
    description = "Báo cáo lỗi ứng dụng trong /var/crash."

    def scan(self):
        files = [p for p in Path("/var/crash").glob("*") if p.is_file()]
        size = sum(du(p) for p in files)
        if not files:
            return []
        return [self.item(f"{len(files)} file trong /var/crash", size, helper=["crash-clean"])]


class SnapRule(Rule):
    id, name, level, admin, method = "snap", "Bản snap cũ", SAFE, True, HELPER
    description = "Revision snap đã bị thay thế (trạng thái disabled)."

    def available(self):
        return have("snap")

    def scan(self):
        try:
            out = subprocess.run(["snap", "list", "--all"], capture_output=True, text=True,
                                 timeout=30).stdout
        except (OSError, subprocess.TimeoutExpired):
            return []
        items = []
        for line in out.splitlines()[1:]:
            cols = line.split()
            if len(cols) >= 4 and "disabled" in cols[-1]:
                name, rev = cols[0], cols[2]
                f = Path(f"/var/lib/snapd/snaps/{name}_{rev}.snap")
                items.append(self.item(f"{name} (revision {rev})", du(f) if f.exists() else 0))
        if not items:
            return []
        total = sum(i.size for i in items)
        detail = ", ".join(i.label for i in items)
        return [self.item(f"{len(items)} revision", total, detail=detail,
                          helper=["snap-remove-old"])]


# --------------------------------------------------------------- Cân nhắc ----

BROWSERS = {
    "google-chrome": ("chrome", ".cache/google-chrome"),
    "chromium": ("chromium", ".cache/chromium"),
    "firefox": ("firefox", ".cache/mozilla"),
    "firefox-snap": ("firefox", "snap/firefox/common/.cache"),
    "chromium-snap": ("chromium", "snap/chromium/common/.cache"),
}


class BrowserCacheRule(Rule):
    id, name, level = "browser", "Cache trình duyệt", CONSIDER
    description = "Trang web sẽ tải chậm hơn ở lần mở đầu. Không mất mật khẩu, lịch sử."

    def roots(self):
        return [self.home / rel for _, rel in BROWSERS.values()]

    def scan(self):
        items = []
        procs = running("chrome", "chromium", "firefox")
        for key, (proc, rel) in BROWSERS.items():
            for it in self._dir_item(self.home / rel, f"{key}: ~/{rel}"):
                if proc in procs:
                    it.checked = False
                    it.disabled_reason = "Trình duyệt đang chạy; đóng trình duyệt rồi quét lại."
                items.append(it)
        return items


class OldCacheRule(Rule):
    id, name, level, method = "cache-old", "~/.cache còn lại", CONSIDER, TRASH
    description = "Thư mục con của ~/.cache không đụng tới hơn 30 ngày. Chuyển vào thùng rác."
    COVERED = {"thumbnails", "pip", "yarn", "pnpm", "google-chrome", "chromium", "mozilla",
               "go-build", "termdeck"}

    def roots(self):
        return [self.home / ".cache"]

    def scan(self):
        days = int(self.settings.get("cache_old_days", 30))
        cutoff = time.time() - days * 86400
        root = self.roots()[0]
        items = []
        try:
            entries = sorted(root.iterdir())
        except OSError:
            return []
        for p in entries:
            if p.name in self.COVERED or p.is_symlink():
                continue
            m = newest_mtime(p)
            if m and m < cutoff:
                size = du(p)
                if size > 0:
                    items.append(self.item(f"~/.cache/{p.name}", size, path=str(p),
                                           mtime=m, detail=f"Không đụng tới từ {time.strftime('%d/%m/%Y', time.localtime(m))}"))
        return items


class DevCacheRule(Rule):
    id, name, level = "devcache", "Cache của công cụ dev", CONSIDER
    description = "Lần build sau sẽ tải hoặc biên dịch lại."

    def roots(self):
        return [self.home / ".gradle/caches", self.home / ".cargo/registry/cache",
                self.home / ".cache/go-build", self.home / ".nuget/packages"]

    def scan(self):
        out = []
        for r in self.roots():
            out += self._dir_item(r, "~/" + str(r.relative_to(self.home)))
        return out


# --------------------------------------------------------------- Chọn tay ----

class DockerRule(Rule):
    id, name, level, method = "docker", "Docker treo", MANUAL, COMMAND
    description = "Image dangling, container đã dừng, build cache. Không đụng volume."
    group_check = False
    KINDS = {"Images": ("Image dangling", ["docker", "image", "prune", "-f"]),
             "Containers": ("Container đã dừng", ["docker", "container", "prune", "-f"]),
             "Build Cache": ("Build cache", ["docker", "builder", "prune", "-f"])}

    def available(self):
        return have("docker")

    def scan(self):
        try:
            r = subprocess.run(["docker", "system", "df", "--format", "{{json .}}"],
                               capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return []
        items = []
        for line in r.stdout.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            kind = d.get("Type")
            if kind not in self.KINDS:
                continue
            size = parse_docker_size(d.get("Reclaimable", "0B"))
            if size > 0:
                label, cmd = self.KINDS[kind]
                items.append(self.item(label, size, command=cmd, checked=False))
        return items


def parse_docker_size(s: str) -> int:
    m = re.match(r"([\d.]+)\s*([kKMGT]?B)", s or "")
    if not m:
        return 0
    mult = {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}[m.group(2)]
    return int(float(m.group(1)) * mult)


def find_dirs(base: Path, match, max_depth: int, skip=("node_modules", ".git")) -> list[Path]:
    """Breadth-first search for directories satisfying `match`, skipping hidden dirs."""
    out = []
    frontier = [(base, 0)]
    while frontier:
        d, depth = frontier.pop()
        try:
            with os.scandir(d) as it:
                entries = [e for e in it if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        for e in entries:
            p = Path(e.path)
            if match(p):
                out.append(p)
                continue
            if e.name.startswith(".") or e.name in skip or depth + 1 >= max_depth:
                continue
            frontier.append((p, depth + 1))
    return out


class NodeModulesRule(Rule):
    id, name, level, method = "node_modules", "node_modules cũ", MANUAL, TRASH
    description = "node_modules trong project không sửa hơn 90 ngày. Chạy npm install để có lại."
    group_check = False
    DAYS = 90

    LOCKFILES = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "bun.lock")

    def base(self) -> Path:
        return Path(self.settings.get("project_root") or self.home)

    def roots(self):
        return [self.base()]

    @classmethod
    def is_project(cls, d: Path) -> bool:
        """A source checkout, not an installed app bundle (Electron apps ship
        node_modules but no lockfile and no VCS directory)."""
        if "/resources/app" in str(d) or not (d / "package.json").is_file():
            return False
        cur = d
        for _ in range(4):
            if (cur / ".git").exists() or any((cur / f).is_file() for f in cls.LOCKFILES):
                return True
            cur = cur.parent
        return False

    def scan(self):
        cutoff = time.time() - self.DAYS * 86400
        found = find_dirs(self.base(), lambda p: p.name == "node_modules", 6,
                          skip=("node_modules", ".git", "snap", "apps", "Applications"))
        items = []
        for nm in found:
            project = nm.parent
            if not self.is_project(project):
                continue
            newest = 0.0
            try:
                for e in os.scandir(project):
                    if e.name in ("node_modules", ".git"):
                        continue
                    try:
                        newest = max(newest, e.stat(follow_symlinks=False).st_mtime)
                    except OSError:
                        pass
            except OSError:
                continue
            if newest and newest < cutoff:
                items.append(self.item(str(nm), du(nm), path=str(nm), checked=False, mtime=newest,
                                       detail=f"Project sửa lần cuối {time.strftime('%d/%m/%Y', time.localtime(newest))}"))
        return items


class UnityBuildRule(Rule):
    id, name, level, method = "unity", "Thư mục build của Unity", MANUAL, TRASH
    description = "Library, Temp, Logs, obj của project Unity không mở hơn 30 ngày. Unity tự tạo lại (lần mở đầu lâu)."
    group_check = False
    DAYS = 30

    def base(self) -> Path:
        return Path(self.settings.get("project_root") or self.home)

    def roots(self):
        return [self.base()]

    def scan(self):
        cutoff = time.time() - self.DAYS * 86400
        projects = find_dirs(self.base(),
                             lambda p: (p / "ProjectSettings/ProjectVersion.txt").is_file(), 6)
        items = []
        for proj in projects:
            lib = proj / "Library"
            last = 0.0
            if lib.is_dir():
                try:
                    for e in os.scandir(lib):
                        try:
                            last = max(last, e.stat(follow_symlinks=False).st_mtime)
                        except OSError:
                            pass
                except OSError:
                    pass
            if not last or last >= cutoff:
                continue
            for sub in ("Library", "Temp", "Logs", "obj"):
                p = proj / sub
                if p.is_dir() and not p.is_symlink():
                    items.append(self.item(str(p), du(p), path=str(p), checked=False, mtime=last,
                                           detail=f"Project mở lần cuối {time.strftime('%d/%m/%Y', time.localtime(last))}"))
        return items


ALL_RULES = [TrashRule, ThumbnailRule, AptCacheRule, AptAutoremoveRule, JournalRule, CrashRule,
             SnapRule, PipCacheRule, JsCacheRule, TmpRule, BrowserCacheRule, OldCacheRule,
             DevCacheRule, DockerRule, NodeModulesRule, UnityBuildRule]


def make_rules(settings: dict | None = None, home: Path = HOME, platform: str | None = None) -> list[Rule]:
    if (platform or os.name) == "nt":
        from termdeck.cleaner.rules_win import WIN_RULES
        return [cls(settings, home) for cls in WIN_RULES]
    return [cls(settings, home) for cls in ALL_RULES]
