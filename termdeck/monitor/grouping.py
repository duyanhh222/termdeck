"""Group processes by application.

Priority (PLAN 6.2):
 1. systemd cgroup `app-<name>-<id>.scope` / `app-<name>@<id>.service`
 2. nearest ancestor whose executable matches a .desktop file
 3. same executable name and same parent
 4. otherwise alone
"""

from __future__ import annotations

import configparser
import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from termdeck.monitor.sampler import ProcInfo

SHELLS = {"bash", "zsh", "sh", "dash", "fish", "ksh", "tcsh", "csh", "tmux: server", "screen"}

_SCOPE = re.compile(r"/app-(?:gnome-|flatpak-|snap\.)?([^/]+?)(?:-\d+\.scope|@[^/]*\.service)$")


@dataclass
class DesktopApp:
    name: str
    icon: str
    exe: str


@dataclass
class Group:
    key: str
    name: str
    icon: str = ""
    procs: list[ProcInfo] = field(default_factory=list)
    subtitle: str = ""
    root: ProcInfo | None = None      # for "job" groups: the command typed in the shell
    host: str | None = None           # for container/app groups: shown in the header already

    @property
    def cpu(self) -> float:
        return sum(p.cpu for p in self.procs)

    @property
    def mem(self) -> int:
        return sum(p.mem for p in self.procs)

    @property
    def pids(self) -> list[int]:
        return [p.pid for p in self.procs]

    @property
    def main(self) -> ProcInfo:
        return min(self.procs, key=lambda p: (p.create_time, p.pid))


def _desktop_dirs() -> list[Path]:
    dirs = [Path.home() / ".local/share"]
    dirs += [Path(p) for p in os.environ.get("XDG_DATA_DIRS",
                                              "/usr/local/share:/usr/share").split(":") if p]
    dirs += [Path("/var/lib/snapd/desktop"), Path("/var/lib/flatpak/exports/share")]
    return [d / "applications" for d in dirs]


_desktop_cache: dict[str, DesktopApp] | None = None


def desktop_apps() -> dict[str, DesktopApp]:
    """Executable basename (and desktop id) -> app info."""
    global _desktop_cache
    if _desktop_cache is not None:
        return _desktop_cache
    out: dict[str, DesktopApp] = {}
    for d in _desktop_dirs():
        if not d.is_dir():
            continue
        for f in d.glob("*.desktop"):
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(f, encoding="utf-8")
                e = cp["Desktop Entry"]
            except Exception:
                continue
            if e.get("NoDisplay", "false") == "true" or not e.get("Exec"):
                continue
            try:
                argv = shlex.split(e["Exec"])
            except ValueError:
                continue
            if not argv:
                continue
            exe = argv[0]
            if os.path.basename(exe) in ("env", "flatpak", "snap") and len(argv) > 1:
                exe = next((a for a in argv[1:] if not a.startswith("-") and "=" not in a), exe)
            app = DesktopApp(e.get("Name", f.stem), e.get("Icon", ""), exe)
            out.setdefault(os.path.basename(exe), app)
            out.setdefault(f.stem.lower(), app)
            out.setdefault(f.stem.rsplit(".", 1)[-1].lower(), app)
    _desktop_cache = out
    return out


def app_for_id(app_id: str, apps: dict[str, DesktopApp]) -> DesktopApp | None:
    """Desktop app for a cgroup/app id ("com.google.Chrome", "dev.warp.Warp")."""
    low = app_id.lower()
    last = low.rsplit(".", 1)[-1]
    app = apps.get(low) or apps.get(last)
    if app:
        return app
    # "com.google.Chrome" vs google-chrome.desktop / Exec=/usr/bin/google-chrome-stable
    if len(last) >= 4:
        for key, a in apps.items():
            if last in key.lower() or last in os.path.basename(a.exe).lower():
                return a
    return None


def cgroup_app(pid: int) -> str | None:
    try:
        data = open(f"/proc/{pid}/cgroup").read()
    except OSError:
        return None
    for line in data.splitlines():
        path = line.split(":", 2)[-1]
        m = _SCOPE.search(path)
        if m:
            name = m.group(1)
            name = re.sub(r"\\x2d", "-", name)
            return name
    return None


def _desktop_for(p: ProcInfo, apps: dict[str, DesktopApp]) -> DesktopApp | None:
    for cand in (os.path.basename(p.exe), p.name,
                 os.path.basename(p.cmdline[0]) if p.cmdline else ""):
        if cand and cand in apps:
            return apps[cand]
    return None


def group_processes(procs: dict[int, ProcInfo], cgroup_lookup=cgroup_app,
                    apps: dict[str, DesktopApp] | None = None, describer=None) -> list[Group]:
    """Group processes by application.

    With a `describer` (termdeck.monitor.describe.Describer) two rules run first:
    processes of one Docker container form a group named after the container,
    and everything started from one command typed in a terminal (a `claude`
    session and the servers it spawned) forms a "job" group."""
    apps = desktop_apps() if apps is None else apps
    groups: dict[str, Group] = {}
    assigned: dict[int, str] = {}

    def add(key: str, name: str, icon: str, p: ProcInfo):
        g = groups.get(key)
        if g is None:
            g = groups[key] = Group(key, name, icon)
        g.procs.append(p)
        assigned[p.pid] = key
        return g

    if describer is not None:
        d = describer
        # 0a. Docker containers
        for p in procs.values():
            cid = d.container_id(p)
            if cid:
                g = add("docker:" + cid, d.container_name(cid), "docker", p)
                g.subtitle = "container Docker"
                g.host = f"Docker: {d.container_name(cid)}"
        # 0b. jobs started from an interactive shell
        for p in procs.values():
            if p.pid in assigned or not p.mine:
                continue
            root = d.job_root(p)
            if root is None:
                continue
            g = add(f"job:{root.pid}:{root.create_time}", d.title(root)[0], "", p)
            if g.root is None:
                g.root = root
                g.subtitle = d.where(root, cwd_of=root)

    # 1. cgroup scopes
    for p in procs.values():
        name = cgroup_lookup(p.pid) if p.mine else None
        if name and name not in ("org.gnome.Terminal", "com.kiaisoft.termdeck"):
            app = app_for_id(name, apps)
            if app:
                add(f"app:{app.name}", app.name, app.icon, p)
            else:
                add("cg:" + name, name, "", p)

    # 2. nearest ancestor matching a .desktop app
    for p in procs.values():
        if p.pid in assigned:
            continue
        # Commands started from a shell are the user's own, not part of the
        # terminal app that hosts the shell: never climb past a shell.
        cur, depth = p, 0
        while cur and depth < 32 and cur.name not in SHELLS:
            app = _desktop_for(cur, apps)
            if app:
                add(f"app:{app.name}", app.name, app.icon, p)
                break
            cur = procs.get(cur.ppid)
            depth += 1

    # 3. same executable and same parent
    for p in procs.values():
        if p.pid in assigned:
            continue
        if describer is not None:
            name = describer.title(p)[0]       # two pythons running different scripts stay apart
            add(f"exe:{name}:{p.ppid}", name, "", p)
        else:
            exe = os.path.basename(p.exe) or p.name
            add(f"exe:{exe}:{p.ppid}", p.name, "", p)

    if describer is not None:
        for g in groups.values():
            if not g.subtitle and g.key.startswith(("exe:", "cg:")):
                g.subtitle = describer.where(g.main)
    return sorted(groups.values(), key=lambda g: g.mem, reverse=True)
