"""ProcessSampler: periodic snapshot of CPU, memory, disk and processes.

Runs in a background thread and publishes `Snapshot` objects on the bus
(topic "sample"). Expensive data (PSS from smaps_rollup, listening ports) is
refreshed less often than the main tick and reused in between.
"""

from __future__ import annotations

import os
import pwd
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import psutil

ME = os.getuid()


@dataclass
class ProcInfo:
    pid: int
    ppid: int
    name: str
    exe: str
    cmdline: list[str]
    uid: int
    user: str
    status: str
    create_time: float
    cpu: float = 0.0            # percent of one core
    rss: int = 0
    pss: int | None = None
    cpu_total: float = 0.0      # accumulated user+system seconds
    threads: int = 0
    ports: list[int] = field(default_factory=list)
    terminal: str | None = None
    io_read: int = 0
    io_write: int = 0

    @property
    def mem(self) -> int:
        return self.pss if self.pss is not None else self.rss

    @property
    def mine(self) -> bool:
        return self.uid == ME

    @property
    def key(self) -> tuple[int, float]:
        return (self.pid, self.create_time)

    def display_cmd(self) -> str:
        return " ".join(self.cmdline) if self.cmdline else f"[{self.name}]"


@dataclass
class Snapshot:
    time: float
    cpu: float                  # 0..100 total
    per_cpu: list[float]
    ncpu: int
    load: tuple[float, float, float]
    mem_used: int
    mem_total: int
    swap_used: int
    swap_total: int
    root_used: int
    root_total: int
    procs: dict[int, ProcInfo]
    cpu_history: list[float]
    mem_history: list[float]
    pss_available: bool


def clean_name(name: str, exe: str) -> str:
    """Thread-renamed processes (node-MainThread) show their program name."""
    if name.endswith("-MainThread") or name.endswith(":MainThread"):
        return name[:-11]
    base = os.path.basename(exe)
    if len(name) == 15 and base.startswith(name):
        return base                      # comm is truncated to 15 chars
    return name


def read_pss(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/smaps_rollup", "rb") as f:
            for line in f:
                if line.startswith(b"Pss:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        return None
    return None


def listening_ports() -> dict[int, list[int]]:
    """pid -> listening TCP ports (only our own processes are visible)."""
    out: dict[int, list[int]] = {}
    try:
        conns = psutil.net_connections(kind="inet")
    except (psutil.AccessDenied, OSError):
        return out
    for c in conns:
        if c.status == psutil.CONN_LISTEN and c.pid and c.laddr:
            ports = out.setdefault(c.pid, [])
            if c.laddr.port not in ports:
                ports.append(c.laddr.port)
    for v in out.values():
        v.sort()
    return out


_users: dict[int, str] = {}


def username(uid: int) -> str:
    if uid not in _users:
        try:
            _users[uid] = pwd.getpwuid(uid).pw_name
        except KeyError:
            _users[uid] = str(uid)
    return _users[uid]


class ProcessSampler:
    HISTORY = 60

    def __init__(self, bus, interval: float = 2.0, idle_interval: float = 5.0):
        self.bus = bus
        self.interval = interval
        self.idle_interval = idle_interval
        self.active = False          # True while the Monitor panel is visible
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._prev_cpu: dict[tuple[int, float], tuple[float, float]] = {}
        self._pss: dict[tuple[int, float], int | None] = {}
        self._ports: dict[int, list[int]] = {}
        self._tick = 0
        self.cpu_history: deque[float] = deque([0.0] * self.HISTORY, maxlen=self.HISTORY)
        self.mem_history: deque[float] = deque([0.0] * self.HISTORY, maxlen=self.HISTORY)
        self.latest: Snapshot | None = None
        self.ncpu = psutil.cpu_count() or 1
        psutil.cpu_percent(None)
        psutil.cpu_percent(None, percpu=True)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="sampler", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def set_active(self, active: bool) -> None:
        self.active = active
        self._wake.set()

    def refresh_now(self) -> None:
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                snap = self.sample()
                self.latest = snap
                self.bus.publish("sample", snap)
            except Exception as e:  # keep sampling whatever happens
                import traceback
                traceback.print_exception(e)
            self._wake.wait(self.interval if self.active else self.idle_interval)
            self._wake.clear()

    def sample(self) -> Snapshot:
        now = time.time()
        self._tick += 1
        full_pass = self.active or self._tick % 3 == 1
        refresh_pss = self._tick % 5 == 1
        if self._tick % 5 == 1 and full_pass:
            self._ports = listening_ports()

        cpu = psutil.cpu_percent(None)
        per = psutil.cpu_percent(None, percpu=True)
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        try:
            du = psutil.disk_usage("/")
            root_used, root_total = du.used, du.total
        except OSError:
            root_used = root_total = 0

        procs: dict[int, ProcInfo] = {}
        seen = set()
        attrs = ["pid", "ppid", "name", "exe", "cmdline", "uids", "status", "create_time",
                 "cpu_times", "memory_info", "num_threads", "terminal"]
        for p in psutil.process_iter(attrs):
            info = p.info
            try:
                ct = info["create_time"] or 0.0
                key = (info["pid"], ct)
                seen.add(key)
                times = info["cpu_times"]
                total = (times.user + times.system) if times else 0.0
                prev = self._prev_cpu.get(key)
                cpu_p = 0.0
                if prev and now > prev[1]:
                    cpu_p = max(0.0, (total - prev[0]) / (now - prev[1]) * 100.0)
                self._prev_cpu[key] = (total, now)
                uid = info["uids"].real if info["uids"] else -1
                if (refresh_pss or key not in self._pss) and full_pass:
                    self._pss[key] = read_pss(info["pid"]) if uid == ME else None
                mi = info["memory_info"]
                procs[info["pid"]] = ProcInfo(
                    pid=info["pid"], ppid=info["ppid"] or 0,
                    name=clean_name(info["name"] or "?", info["exe"] or ""),
                    exe=info["exe"] or "", cmdline=info["cmdline"] or [], uid=uid,
                    user=username(uid), status=info["status"] or "", create_time=ct,
                    cpu=cpu_p, rss=mi.rss if mi else 0, pss=self._pss.get(key),
                    cpu_total=total, threads=info["num_threads"] or 0,
                    ports=self._ports.get(info["pid"], []), terminal=info["terminal"])
            except (psutil.Error, AttributeError, TypeError):
                continue
        for k in list(self._prev_cpu):
            if k not in seen:
                del self._prev_cpu[k]
                self._pss.pop(k, None)

        self.cpu_history.append(cpu)
        self.mem_history.append((vm.total - vm.available) / vm.total * 100 if vm.total else 0)
        return Snapshot(
            time=now, cpu=cpu, per_cpu=per, ncpu=self.ncpu, load=os.getloadavg(),
            mem_used=vm.total - vm.available, mem_total=vm.total, swap_used=sw.used,
            swap_total=sw.total, root_used=root_used, root_total=root_total, procs=procs,
            cpu_history=list(self.cpu_history), mem_history=list(self.mem_history),
            pss_available=any(p.pss is not None for p in procs.values()))
