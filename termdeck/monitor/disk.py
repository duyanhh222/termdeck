"""Partitions and DiskScanner (PLAN 7.1).

* real on-disk size (st_blocks * 512), hard links counted once
* never crosses into another filesystem, never follows symlinks
* unreadable directories are flagged and summed, not raised
* cancellable; publishes partial results while running
"""

from __future__ import annotations

import heapq
import os
import stat
import threading
import time
from dataclasses import dataclass

import psutil

SKIP_FS = {"tmpfs", "devtmpfs", "squashfs", "overlay", "proc", "sysfs", "cgroup2", "devpts",
           "efivarfs", "fuse.portal", "fuse.gvfsd-fuse", "autofs", "nsfs", "tracefs", "ramfs"}

TYPES = {
    "Video": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv"},
    "Ảnh": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".raw", ".psd", ".tif", ".tiff",
            ".svg", ".bmp", ".exr", ".hdr", ".tga"},
    "Âm thanh": {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus"},
    "Nén / ảnh đĩa": {".zip", ".tar", ".gz", ".xz", ".bz2", ".7z", ".rar", ".zst", ".iso",
                      ".img", ".deb", ".rpm", ".appimage", ".snap", ".tgz"},
    "Tài liệu": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".txt",
                 ".md", ".epub"},
    "Log": {".log"},
    "Mã nguồn": {".py", ".js", ".ts", ".tsx", ".jsx", ".c", ".h", ".cpp", ".cs", ".java",
                 ".go", ".rs", ".rb", ".php", ".json", ".yaml", ".yml", ".html", ".css"},
    "Thư viện / binary": {".so", ".a", ".o", ".dll", ".bin", ".jar", ".pyc", ".class",
                          ".node", ".wasm"},
    "Cơ sở dữ liệu": {".db", ".sqlite", ".sqlite3", ".ldb", ".mdb"},
}
_EXT_TYPE = {ext: t for t, exts in TYPES.items() for ext in exts}


def file_type(name: str) -> str:
    return _EXT_TYPE.get(os.path.splitext(name)[1].lower(), "Khác")


@dataclass
class Partition:
    mountpoint: str
    device: str
    fstype: str
    used: int
    total: int

    @property
    def percent(self) -> float:
        return self.used / self.total * 100 if self.total else 0.0


def partitions() -> list[Partition]:
    out, seen = [], set()
    for p in psutil.disk_partitions(all=False):
        if (p.fstype in SKIP_FS or p.device in seen or p.mountpoint.startswith("/snap")
                or not p.fstype or "cdrom" in p.opts):
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue
        seen.add(p.device)
        out.append(Partition(p.mountpoint, p.device, p.fstype, u.used, u.total))
    return out


SEP = os.sep
WINDOWS = os.name == "nt"


def join(base: str, name: str) -> str:
    return base.rstrip(SEP) + SEP + name


def disk_size(st) -> int:
    """Real on-disk size; Windows has no st_blocks, so the file length stands in."""
    blocks = getattr(st, "st_blocks", None)
    return st.st_size if blocks is None else blocks * 512


def is_reparse(entry) -> bool:
    """Junctions and symlinked folders (Windows): never descend into them."""
    try:
        if entry.is_symlink():
            return True
        j = getattr(entry, "is_junction", None)
        return bool(j and j())
    except OSError:
        return True


FILES_PER_DIR = 20
MIN_FILE = 1024 * 1024          # smaller files are only counted in "N file nhỏ khác"
OTHER = "\0other"


class Node:
    """A directory (with sub-directories) or a file shown in the tree.

    To keep memory bounded on trees with millions of files, a directory keeps
    only its FILES_PER_DIR largest files; the rest are summed into one
    "N file khác" entry. Directories are always kept."""

    __slots__ = ("name", "_path", "is_dir", "size", "mtime", "children", "unreadable", "files",
                 "parent", "top_files", "other_size", "other_count", "is_other")

    def __init__(self, name, path, is_dir, size=0, mtime=0.0, children=None, unreadable=False,
                 parent=None):
        # Only the scan root (and display-only file nodes) store a path; the rest
        # derive it from their parent chain to save memory on huge trees.
        self.name, self._path, self.is_dir = name, path, is_dir
        self.size, self.mtime = size, mtime
        self.children = children          # sub-directories only
        self.unreadable = unreadable
        self.files = 0                    # entries below (dirs + files)
        self.parent = parent
        self.top_files: list | None = None   # heap of (size, name, mtime), created lazily
        self.other_size = 0
        self.other_count = 0
        self.is_other = False

    def __repr__(self):
        return f"Node({self.path!r}, {self.size})"

    @property
    def path(self) -> str:
        if self._path is not None:
            return self._path
        return join(self.parent.path, self.name)

    def add_file(self, name: str, size: int, mtime: float) -> None:
        item = (size, name, mtime)
        if size < MIN_FILE:
            self.other_size += size
            self.other_count += 1
            return
        if self.top_files is None:
            self.top_files = []
        if len(self.top_files) < FILES_PER_DIR:
            heapq.heappush(self.top_files, item)
            return
        if size > self.top_files[0][0]:
            item = heapq.heapreplace(self.top_files, item)
        self.other_size += item[0]
        self.other_count += 1

    def entries(self) -> list["Node"]:
        """Sub-directories, kept files, and the aggregated rest, for display."""
        out = list(self.children or [])
        base = self.path.rstrip(SEP)
        for size, name, mtime in list(self.top_files or []):
            out.append(Node(name, base + SEP + name, False, size, mtime, parent=self))
        if self.other_count:
            o = Node(f"({self.other_count:,} file nhỏ)".replace(",", "."), base + SEP + OTHER,
                     False, self.other_size, 0.0, parent=self)
            o.is_other = True
            out.append(o)
        return out

    def sorted_children(self) -> list["Node"]:
        return sorted(self.entries(), key=lambda n: n.size, reverse=True)

    def find(self, path: str) -> "Node | None":
        if path == self.path:
            return self
        if not self.is_dir or not path.startswith(self.path.rstrip(SEP) + SEP):
            return None
        rest = path[len(self.path.rstrip(SEP)) + 1:]
        if SEP not in rest:
            for e in self.entries():
                if e.name == rest:
                    return e
            return None
        head = rest.split(SEP, 1)[0]
        for c in self.children or []:
            if c.name == head:
                return c.find(path)
        return None

    def remove_child(self, child: "Node") -> None:
        """Account for a deleted entry (directory or kept file)."""
        removed = False
        if child.is_dir and self.children and child in self.children:
            self.children.remove(child)
            removed = True
        elif not child.is_dir and not child.is_other and self.top_files:
            for i, (sz, nm, _mt) in enumerate(self.top_files):
                if nm == child.name:
                    self.top_files.pop(i)
                    heapq.heapify(self.top_files)
                    removed = True
                    break
        if removed:
            n = self
            while n is not None:
                n.size -= child.size
                n.files -= child.files + 1
                n = n.parent


@dataclass
class ScanResult:
    root: Node
    largest: list[tuple[int, str]]          # (size, path), biggest first
    by_type: dict[str, tuple[int, int]]     # type -> (bytes, count)
    unreadable: list[str]
    entries: int
    done: bool
    seconds: float


class DiskScanner:
    """Scan one directory tree in a thread. Use `start()` then poll/subscribe."""

    LARGEST = 100

    def __init__(self, root: str, on_progress=None, on_done=None, progress_every: float = 0.3):
        self.root_path = os.path.abspath(root)
        self.on_progress = on_progress
        self.on_done = on_done
        self.progress_every = progress_every
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.entries = 0
        self._largest: list[tuple[int, str]] = []
        self._types: dict[str, list[int]] = {}
        self._unreadable: list[str] = []
        self._inodes: set[tuple[int, int]] = set()
        self._t0 = 0.0
        self.root: Node | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self.run, name="disk-scan", daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def join(self, timeout=None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def result(self, done: bool) -> ScanResult:
        types = {k: (v[0], v[1]) for k, v in self._types.items()}
        return ScanResult(self.root, sorted(self._largest, reverse=True), types,
                          list(self._unreadable), self.entries, done,
                          time.time() - self._t0)

    def run(self) -> ScanResult:
        self._t0 = time.time()
        try:
            st = os.lstat(self.root_path)
        except OSError:
            self.root = Node(os.path.basename(self.root_path) or self.root_path, self.root_path, True,
                             unreadable=True, children=[])
            res = self.result(True)
            if self.on_done:
                self.on_done(res)
            return res
        self.root = Node(os.path.basename(self.root_path) or self.root_path, self.root_path, True,
                         mtime=st.st_mtime, children=[])
        self._dev = st.st_dev
        self._last = time.time()
        self._walk(self.root)
        res = self.result(not self.cancelled)
        if self.on_done:
            self.on_done(res)
        return res

    def _walk(self, node: Node) -> None:
        # Iterative DFS keeps deep trees off the Python stack.
        stack = [(node, None)]
        while stack:
            if self._cancel.is_set():
                return
            cur, it = stack[-1]
            if it is None:
                try:
                    it = os.scandir(cur.path)
                except OSError:
                    cur.unreadable = True
                    self._unreadable.append(cur.path)
                    stack.pop()
                    self._finish(cur)
                    continue
                stack[-1] = (cur, it)
            pushed = False
            for entry in it:
                self.entries += 1
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                size = disk_size(st)
                if stat.S_ISDIR(st.st_mode):
                    if WINDOWS:
                        if is_reparse(entry):
                            continue
                    elif st.st_dev != self._dev:
                        continue
                    child = Node(entry.name, None, True, size, st.st_mtime, [], parent=cur)
                    cur.children.append(child)
                    self._bubble(cur, size)
                    stack.append((child, None))
                    pushed = True
                    break
                if st.st_nlink > 1:
                    ino = (st.st_dev, st.st_ino)
                    if ino in self._inodes:
                        size = 0
                    else:
                        self._inodes.add(ino)
                cur.add_file(entry.name, size, st.st_mtime)
                self._bubble(cur, size)
                if stat.S_ISREG(st.st_mode) and size:
                    item = (size, entry.path)
                    if len(self._largest) < self.LARGEST:
                        heapq.heappush(self._largest, item)
                    elif size > self._largest[0][0]:
                        heapq.heapreplace(self._largest, item)
                    t = self._types.setdefault(file_type(entry.name), [0, 0])
                    t[0] += size
                    t[1] += 1
                if self.on_progress and time.time() - self._last > self.progress_every:
                    self._last = time.time()
                    self.on_progress(self.result(False))
            if not pushed:
                try:
                    it.close()
                except Exception:
                    pass
                stack.pop()
                self._finish(cur)

    @staticmethod
    def _bubble(node: Node, size: int) -> None:
        """Add one entry of `size` bytes to a directory and all its ancestors, so
        partial results during the scan are consistent (a child never exceeds its parent)."""
        while node is not None:
            node.size += size
            node.files += 1
            node = node.parent

    def _finish(self, node: Node) -> None:
        pass
