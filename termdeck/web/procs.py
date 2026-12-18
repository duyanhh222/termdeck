"""Process list for the web edition: sample, group by program, end processes.

Portable (psutil only). Windows has no uid, so "mine" compares user names;
it has no SIGTERM either, so ending a process is always TerminateProcess,
escalated through UAC when Windows refuses.
"""

from __future__ import annotations

import getpass
import os
import subprocess
import time
from dataclasses import dataclass, field

import psutil

WINDOWS = os.name == "nt"

# Ending one of these takes the session or the whole machine down.
WIN_PROTECTED = {"system", "system idle process", "registry", "secure system", "memory compression",
                 "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
                 "lsass.exe", "lsaiso.exe", "svchost.exe", "dwm.exe", "fontdrvhost.exe",
                 "sihost.exe", "ctfmon.exe", "msmpeng.exe", "audiodg.exe", "spoolsv.exe"}
LINUX_PROTECTED_PREFIX = ("systemd", "gdm", "dbus", "polkit", "login", "init", "NetworkManager",
                          "wpa_supplicant", "udisksd", "accounts-daemon", "Xorg", "gnome-shell")
OWN_HELPERS = {"msedgewebview2.exe", "conhost.exe", "openconsole.exe", "winpty-agent.exe"}


def _short_user(name: str) -> str:
    return name.rsplit("\\", 1)[-1] if name else ""


try:
    ME = _short_user(getpass.getuser())
except Exception:
    ME = ""


@dataclass
class Proc:
    pid: int
    ppid: int
    name: str
    exe: str
    cmd: str
    user: str
    create_time: float
    cpu: float = 0.0
    mem: int = 0
    threads: int = 0

    @property
    def mine(self) -> bool:
        return bool(self.user) and self.user.lower() == ME.lower()


@dataclass
class Sample:
    time: float
    cpu: float
    ncpu: int
    mem_used: int
    mem_total: int
    swap_used: int
    swap_total: int
    disk_used: int
    disk_total: int
    disk_path: str
    procs: dict[int, Proc] = field(default_factory=dict)


def system_drive() -> str:
    if WINDOWS:
        return os.environ.get("SystemDrive", "C:") + "\\"
    return "/"


class Sampler:
    def __init__(self):
        self._prev: dict[tuple[int, float], tuple[float, float]] = {}
        self.ncpu = psutil.cpu_count() or 1
        psutil.cpu_percent(None)
        self.latest: Sample | None = None

    def sample(self) -> Sample:
        now = time.time()
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        drive = system_drive()
        try:
            du = psutil.disk_usage(drive)
            used, total = du.used, du.total
        except OSError:
            used = total = 0
        s = Sample(now, psutil.cpu_percent(None), self.ncpu, vm.total - vm.available, vm.total,
                   sw.used, sw.total, used, total, drive)
        seen = set()
        attrs = ["pid", "ppid", "name", "exe", "cmdline", "username", "create_time", "cpu_times",
                 "memory_info", "num_threads"]
        for p in psutil.process_iter(attrs):
            i = p.info
            try:
                ct = i["create_time"] or 0.0
                key = (i["pid"], ct)
                seen.add(key)
                t = i["cpu_times"]
                total_cpu = (t.user + t.system) if t else 0.0
                prev = self._prev.get(key)
                cpu = 0.0
                if prev and now > prev[1]:
                    cpu = max(0.0, (total_cpu - prev[0]) / (now - prev[1]) * 100.0)
                self._prev[key] = (total_cpu, now)
                if WINDOWS and i["pid"] == 0:
                    continue                                   # "System Idle Process"
                mi = i["memory_info"]
                cmdline = i["cmdline"] or []
                s.procs[i["pid"]] = Proc(
                    pid=i["pid"], ppid=i["ppid"] or 0, name=i["name"] or "?", exe=i["exe"] or "",
                    cmd=" ".join(cmdline) if cmdline else "", user=_short_user(i["username"] or ""),
                    create_time=ct, cpu=cpu, mem=mi.rss if mi else 0,
                    threads=i["num_threads"] or 0)
            except (psutil.Error, AttributeError, TypeError):
                continue
        for k in list(self._prev):
            if k not in seen:
                del self._prev[k]
        self.latest = s
        return s


def app_name(p: Proc) -> str:
    n = p.name
    if n.lower().endswith(".exe"):
        n = n[:-4]
    return n


def protected_pids(procs: dict[int, Proc], own_pid: int | None = None) -> set[int]:
    own_pid = own_pid or os.getpid()
    out: set[int] = set()
    # this app, the programs that started it, and its window/console helpers
    cur, depth = procs.get(own_pid), 0
    while cur is not None and depth < 16:
        out.add(cur.pid)
        cur = procs.get(cur.ppid) if cur.ppid != cur.pid else None
        depth += 1
    out.add(own_pid)
    children: dict[int, list[Proc]] = {}
    for p in procs.values():
        children.setdefault(p.ppid, []).append(p)
    for c in children.get(own_pid, []):
        if c.name.lower() in OWN_HELPERS:
            stack = [c]
            while stack:
                x = stack.pop()
                if x.pid not in out:
                    out.add(x.pid)
                    stack += children.get(x.pid, [])
    for p in procs.values():
        if WINDOWS:
            if p.pid in (0, 4) or p.name.lower() in WIN_PROTECTED:
                out.add(p.pid)
        else:
            if p.pid in (1, 2) or p.ppid == 2:
                out.add(p.pid)
            elif not p.mine and p.name.startswith(LINUX_PROTECTED_PREFIX):
                out.add(p.pid)
    return out


def grouped(sample: Sample, per_core: bool = True) -> list[dict]:
    """Processes grouped by program, biggest memory first, ready for JSON."""
    prot = protected_pids(sample.procs)
    scale = 1.0 if per_core else 1.0 / max(1, sample.ncpu)
    groups: dict[str, dict] = {}
    for p in sample.procs.values():
        name = app_name(p)
        g = groups.get(name.lower())
        if g is None:
            g = groups[name.lower()] = {"key": name.lower(), "name": name, "cpu": 0.0, "mem": 0,
                                        "procs": []}
        g["cpu"] += p.cpu * scale
        g["mem"] += p.mem
        g["procs"].append({
            "pid": p.pid, "ppid": p.ppid, "name": p.name, "cpu": round(p.cpu * scale, 1),
            "mem": p.mem, "user": p.user, "cmd": p.cmd[:400], "exe": p.exe, "mine": p.mine,
            "protected": p.pid in prot, "started": p.create_time, "threads": p.threads})
    out = sorted(groups.values(), key=lambda g: g["mem"], reverse=True)
    for g in out:
        g["cpu"] = round(g["cpu"], 1)
        g["procs"].sort(key=lambda x: x["mem"], reverse=True)
    return out


# ------------------------------------------------------------------ kill ----

def end_processes(targets: list[tuple[int, float]], force: bool = False) -> dict:
    """End processes given as (pid, create_time). Returns
    {"done": [pid], "need_admin": [pid], "failed": [[pid, reason]]}.
    A pid whose start time no longer matches has been reused and is skipped."""
    done, need_admin, failed = [], [], []
    snap = {p.pid: p for p in (Sampler().sample().procs.values())}
    prot = protected_pids(snap)
    for pid, started in targets:
        if pid in prot:
            failed.append([pid, "được bảo vệ"])
            continue
        try:
            p = psutil.Process(pid)
            if started and abs(p.create_time() - started) > 1.0:
                done.append(pid)                               # already gone, pid reused
                continue
            if force or WINDOWS:
                p.kill()
            else:
                p.terminate()
            done.append(pid)
        except psutil.NoSuchProcess:
            done.append(pid)
        except psutil.AccessDenied:
            need_admin.append(pid)
        except (psutil.Error, OSError) as e:
            failed.append([pid, str(e)])
    return {"done": done, "need_admin": need_admin, "failed": failed}


def end_as_admin(pids: list[int], force: bool = False) -> dict:
    """Ask the system for admin rights (UAC on Windows, polkit on Linux), then end `pids`.
    Returns {"ok": bool, "cancelled": bool, "message": str}."""
    snap = {p.pid: p for p in (Sampler().sample().procs.values())}
    prot = protected_pids(snap)
    pids = [int(p) for p in pids if int(p) not in prot and int(p) in snap]
    if not pids:
        return {"ok": True, "cancelled": False, "message": ""}
    if WINDOWS:
        args = "/F " + " ".join(f"/PID {p}" for p in pids)
        code = run_elevated("taskkill.exe", args)
        if code == -1223:
            return {"ok": False, "cancelled": True, "message": "Đã huỷ ở hộp thoại quyền admin."}
        return {"ok": code == 0, "cancelled": False,
                "message": "" if code == 0 else f"taskkill trả về mã {code}"}
    sig = "SIGKILL" if force else "SIGTERM"
    try:
        r = subprocess.run(["pkexec", "/usr/bin/kill", f"-{sig}", "--", *map(str, pids)],
                           capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "cancelled": False, "message": str(e)}
    if r.returncode in (126, 127):
        return {"ok": False, "cancelled": True, "message": "Chưa nhập mật khẩu admin (đã huỷ)."}
    return {"ok": r.returncode == 0, "cancelled": False, "message": r.stderr.strip()[:300]}


def run_elevated(program: str, params: str, timeout_ms: int = 120000) -> int:
    """Windows: run `program params` elevated (shows the UAC prompt) and wait.
    Returns the exit code, or -1223 when the user declined, or a negative error."""
    import ctypes
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
                    ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
                    ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
                    ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE),
                    ("hProcess", wintypes.HANDLE)]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL

    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040                       # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = program
    info.lpParameters = params
    info.nShow = 0                                # SW_HIDE
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        err = ctypes.get_last_error()
        return -1223 if err == 1223 else -(err or 1)   # 1223 = ERROR_CANCELLED
    if not info.hProcess:
        return 0
    try:
        kernel32.WaitForSingleObject(info.hProcess, timeout_ms)
        code = wintypes.DWORD(0)
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)
