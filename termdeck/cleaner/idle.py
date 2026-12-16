"""IdleDetector: processes that are probably left over (PLAN 9).

Four kinds: zombie, orphan, duplicate, long-sleeping. Never kills anything;
it only returns suggestions with a concrete reason.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from termdeck import paths
from termdeck.monitor.sampler import ProcInfo

ZOMBIE, ORPHAN, DUPLICATE, SLEEPING = "zombie", "orphan", "duplicate", "sleeping"
KIND_LABEL = {ZOMBIE: "Zombie", ORPHAN: "Mồ côi", DUPLICATE: "Trùng", SLEEPING: "Ngủ lâu"}

DEV_TOOLS = {"node", "python", "python3", "ruby", "php", "java", "go", "cargo", "vite",
             "webpack", "next", "uvicorn", "gunicorn", "deno", "bun", "npm", "yarn", "pnpm",
             "esbuild", "tsc", "tsserver", "nodemon", "rails", "flask", "celery", "dotnet",
             "gradle", "mvn", "jest", "vitest", "ng", "nuxt", "php-fpm", "redis-server"}
PROTECTED = {"systemd", "gnome-shell", "Xorg", "Xwayland", "pipewire", "pipewire-pulse",
             "wireplumber", "dbus-daemon", "dbus-broker", "gnome-session-binary",
             "gsd-", "ibus-daemon", "at-spi", "evolution", "gvfs", "tracker", "xdg-",
             "gnome-keyring-daemon", "snapd", "ssh-agent", "gpg-agent", "pulseaudio",
             "termdeck", "tmux", "screen", "nautilus", "mutter", "gjs"}
GUI_HINT = re.compile(r"(electron|--type=renderer|chrome|firefox|code|unityhub|Unity|slack|"
                      r"discord|spotify|telegram|zoom|teams)", re.I)


@dataclass
class Suggestion:
    kind: str
    proc: ProcInfo
    reason: str
    checked: bool = True
    estimated: bool = False
    cwd: str = ""
    gui: bool = False
    parent: ProcInfo | None = None
    extra_pids: list[int] = field(default_factory=list)


def _cwd(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return ""


def _cgroup(pid: int) -> str:
    try:
        return open(f"/proc/{pid}/cgroup").read()
    except OSError:
        return ""


def is_protected(p: ProcInfo, protected_pids: set[int]) -> bool:
    if p.pid in protected_pids or p.pid == 1 or not p.mine:
        return True
    return any(p.name == n or p.name.startswith(n) for n in PROTECTED)


def managed_by_systemd_service(pid: int) -> bool:
    cg = _cgroup(pid)
    return bool(re.search(r"/[^/]+\.service$", cg.strip().splitlines()[-1] if cg.strip() else "")) \
        and "/app.slice/app-" not in cg


def in_container(pid: int) -> bool:
    cg = _cgroup(pid)
    return "docker" in cg or "containerd" in cg or "libpod" in cg


def has_gui(p: ProcInfo) -> bool:
    try:
        env = open(f"/proc/{p.pid}/environ", "rb").read()
    except OSError:
        env = b""
    return bool(GUI_HINT.search(p.display_cmd())) or (
        (b"DISPLAY=" in env or b"WAYLAND_DISPLAY=" in env) and p.terminal is None
        and "/app.slice/app-" in _cgroup(p.pid))


def _norm_cmd(p: ProcInfo) -> str:
    return re.sub(r"\b\d{2,5}\b", "#", " ".join(p.cmdline))


class SampleStore:
    """CPU time samples persisted across runs, keyed by (pid, create_time)."""

    def __init__(self, path: Path | None = None):
        self.path = path or paths.state_dir() / "proc-samples.json"
        self.data: dict[str, list[float]] = {}   # key -> [first_seen, cpu_total, last_change]
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            pass

    def update(self, procs: dict[int, ProcInfo], now: float | None = None) -> None:
        now = now or time.time()
        alive = set()
        for p in procs.values():
            k = f"{p.pid}:{p.create_time:.2f}"
            alive.add(k)
            rec = self.data.get(k)
            if rec is None:
                self.data[k] = [now, p.cpu_total, now]
            elif p.cpu_total > rec[1] + 0.05:
                rec[1], rec[2] = p.cpu_total, now
        for k in list(self.data):
            if k not in alive:
                del self.data[k]

    def idle_since(self, p: ProcInfo) -> tuple[float | None, bool]:
        """(seconds without CPU progress, estimated?)"""
        rec = self.data.get(f"{p.pid}:{p.create_time:.2f}")
        if rec is None:
            return None, True
        return time.time() - rec[2], (rec[2] == rec[0])

    def save(self) -> None:
        try:
            paths.ensure(self.path.parent)
            self.path.write_text(json.dumps(self.data))
        except OSError:
            pass


class IdleDetector:
    def __init__(self, idle_hours: float = 6, idle_ram_mb: int = 150, ignore: list[str] | None = None,
                 store: SampleStore | None = None):
        self.idle_hours = idle_hours
        self.idle_ram = idle_ram_mb * 1024 * 1024
        self.ignore = set(ignore or [])
        self.store = store or SampleStore()

    @staticmethod
    def ignore_key(p: ProcInfo, cwd: str) -> str:
        return f"{p.name}|{cwd}"

    def detect(self, procs: dict[int, ProcInfo], protected_pids: set[int],
               tab_pids: set[int], ports_lookup=None) -> list[Suggestion]:
        self.store.update(procs)
        user_mgr = {p.pid for p in procs.values() if p.name == "systemd" and p.mine}

        def descends_from(p: ProcInfo, roots: set[int]) -> bool:
            cur, n = p, 0
            while cur and n < 64:
                if cur.pid in roots:
                    return True
                cur = procs.get(cur.ppid)
                n += 1
            return False

        out: list[Suggestion] = []
        taken: set[int] = set()

        def eligible(p: ProcInfo) -> bool:
            if is_protected(p, protected_pids) or descends_from(p, tab_pids):
                return False
            if in_container(p.pid):
                return False
            return True

        for p in procs.values():
            if not eligible(p):
                continue
            cwd = _cwd(p.pid)
            if self.ignore_key(p, cwd) in self.ignore:
                continue
            # Zombie
            if p.status == "zombie":
                parent = procs.get(p.ppid)
                out.append(Suggestion(ZOMBIE, p, f"Đã thoát nhưng tiến trình cha "
                                      f"{parent.name if parent else p.ppid} (PID {p.ppid}) chưa thu dọn.",
                                      parent=parent, cwd=cwd))
                taken.add(p.pid)
                continue
            # Orphan
            if (p.ppid == 1 or p.ppid in user_mgr) and p.terminal is None \
                    and not managed_by_systemd_service(p.pid):
                base = os.path.basename(p.cmdline[0]) if p.cmdline else p.name
                is_dev = p.name in DEV_TOOLS or base in DEV_TOOLS or \
                    any(os.path.basename(a) in DEV_TOOLS for a in p.cmdline[:2])
                if is_dev or p.ports:
                    gui = has_gui(p)
                    port_s = (" Đang mở cổng " + ", ".join(f":{x}" for x in p.ports) + ".") if p.ports else ""
                    out.append(Suggestion(
                        ORPHAN, p, f"Terminal đã mở nó đã đóng; tiến trình vẫn chạy nền.{port_s}",
                        checked=not gui, cwd=cwd, gui=gui))
                    taken.add(p.pid)

        # Duplicates: same exe + cwd + command (ignoring port numbers); keep newest.
        buckets: dict[tuple, list[ProcInfo]] = {}
        for p in procs.values():
            if p.pid in taken or not p.exe or not eligible(p) or p.status == "zombie":
                continue
            if not p.cmdline or os.path.basename(p.exe) not in DEV_TOOLS and \
                    p.name not in DEV_TOOLS:
                continue
            procs_parent = procs.get(p.ppid)
            if procs_parent and procs_parent.exe == p.exe:
                continue     # workers of the same program
            buckets.setdefault((p.exe, _cwd(p.pid), _norm_cmd(p)), []).append(p)
        for key, group in buckets.items():
            if len(group) < 2:
                continue
            group.sort(key=lambda x: x.create_time)
            newest = group[-1]
            for p in group[:-1]:
                if self.ignore_key(p, key[1]) in self.ignore:
                    continue
                out.append(Suggestion(DUPLICATE, p, f"Cùng lệnh, cùng thư mục với PID {newest.pid} "
                                      f"(mới hơn). Giữ lại bản mới nhất.", cwd=key[1]))
                taken.add(p.pid)

        # Long sleeping
        limit = self.idle_hours * 3600
        for p in procs.values():
            if p.pid in taken or not eligible(p) or p.mem < self.idle_ram:
                continue
            if p.status == "zombie":
                continue
            idle, estimated = self.store.idle_since(p)
            age = time.time() - p.create_time
            if estimated:
                # Never observed changing: estimate from lifetime average.
                if age < limit or p.cpu_total / max(age, 1) > 0.001:
                    continue
                idle = age
            if idle is None or idle < limit:
                continue
            if _has_network(p.pid):
                continue
            gui = has_gui(p)
            cwd = _cwd(p.pid)
            if self.ignore_key(p, cwd) in self.ignore:
                continue
            hours = idle / 3600
            out.append(Suggestion(
                SLEEPING, p, f"Không dùng CPU trong {hours:.0f} giờ"
                f"{' (ước lượng)' if estimated else ''} mà vẫn giữ {p.mem // (1024 * 1024)} MB RAM.",
                checked=not gui, estimated=estimated, cwd=cwd, gui=gui))
        self.store.save()
        order = {ZOMBIE: 0, ORPHAN: 1, DUPLICATE: 2, SLEEPING: 3}
        out.sort(key=lambda s: (order[s.kind], -s.proc.mem))
        return out


def _has_network(pid: int) -> bool:
    """Any established inet socket open by the process."""
    try:
        import psutil
        proc = psutil.Process(pid)
        conns = getattr(proc, "net_connections", None) or proc.connections
        return any(c.status == psutil.CONN_ESTABLISHED for c in conns(kind="inet"))
    except Exception:
        return False
