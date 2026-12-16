"""Tell the user *what* a process is and *where it came from*.

A bare executable name ("python", "node", "mysqld") says little. This module
derives, from data the kernel already exposes:

  - a better title for interpreter processes: the script, module or npm
    package they run (``python -m localstack.runtime.main`` -> "localstack");
  - the host it lives in, from its cgroup: a Docker container, a system or
    user service, a desktop app, or the terminal app it was started from;
  - the "job": the command the user typed into an interactive shell that
    this process descends from (the MCP servers below a ``claude`` session);
  - the working directory of that job, shortened with ``~``.

Everything is cached per (pid, start time) and refreshed lazily, so calling it
for every process on every tick stays cheap.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass

from termdeck.monitor.sampler import ProcInfo

SHELLS = {"bash", "zsh", "sh", "dash", "fish", "ksh", "tcsh", "csh", "tmux: server", "screen"}

INTERPRETERS = re.compile(r"^(python[\d.]*|pypy[\d.]*|node|nodejs|bun|deno|ruby[\d.]*|perl[\d.]*|"
                          r"php[\d.]*|java|uv|uvx|npx|tsx|ts-node)$")

# file names that say nothing on their own: use the folder / package instead
GENERIC_SCRIPTS = {"__main__.py", "main.py", "app.py", "run.py", "server.py", "cli.py", "manage.py",
                   "index.js", "index.mjs", "index.cjs", "cli.js", "cli.mjs", "main.js", "server.js",
                   "app.js", "start.js", "run.js", "bin.js", "index.ts", "main.ts"}

# options that consume the next argument, per interpreter family
_VALUE_OPTS = {
    "python": {"-W", "-X", "-Q", "--check-hash-based-pycs"},
    "node": {"-r", "--require", "--import", "--loader", "--experimental-loader", "-C", "--conditions",
             "--max-old-space-size", "--title", "--env-file", "--inspect-port"},
    "java": {"-cp", "-classpath", "--class-path", "-p", "--module-path", "--add-opens",
             "--add-exports", "--add-modules"},
    "ruby": {"-I", "-r", "-C", "-E"},
    "perl": {"-I", "-M", "-m"},
}

_DOCKER = re.compile(r"/docker-([0-9a-f]{12,64})\.scope$")
_SERVICE = re.compile(r"/([^/]+)\.service$")
_APP_SCOPE = re.compile(r"/app-(?:gnome-|flatpak-|snap\.)?([^/]+?)(?:-\d+\.scope|@[^/]*\.service)$")
_TERMINAL_SLICE = re.compile(r"/app-(?:gnome-)?([^/]+?)\.slice/vte-spawn-[^/]+\.scope$")


@dataclass
class Host:
    kind: str      # "docker" | "service" | "user-service" | "app" | "terminal" | ""
    id: str        # container id, unit name, app id
    name: str      # what to show


NO_HOST = Host("", "", "")


def _family(exe_name: str) -> str:
    for fam in ("python", "pypy", "node", "java", "ruby", "perl", "php"):
        if exe_name.startswith(fam):
            return "python" if fam == "pypy" else fam
    return exe_name


def _node_package(path: str) -> str | None:
    """.../node_modules/@scope/pkg/dist/cli.js -> @scope/pkg; .bin/foo -> foo."""
    parts = path.split("/")
    if "node_modules" not in parts:
        return None
    i = len(parts) - 1 - parts[::-1].index("node_modules")
    rest = parts[i + 1:]
    if not rest:
        return None
    if rest[0] == ".bin" and len(rest) > 1:
        return rest[1]
    if rest[0].startswith("@") and len(rest) > 1:
        return f"{rest[0]}/{rest[1]}"
    return rest[0]


def _script_title(path: str) -> str:
    if "/" in path:
        path = os.path.normpath(path)       # node_modules/.bin/../jest/bin/jest.js
    pkg = _node_package(path)
    if pkg:
        return pkg
    base = os.path.basename(path.rstrip("/"))
    if base in GENERIC_SCRIPTS:
        parent = os.path.basename(os.path.dirname(path.rstrip("/")))
        if parent in ("bin", "src", "dist", "lib", "build", "", "."):
            parent = os.path.basename(os.path.dirname(os.path.dirname(path.rstrip("/")))) or parent
        if parent:
            return f"{parent}/{base}"
    return base


def program_title(p: ProcInfo) -> tuple[str, str | None]:
    """(title, interpreter). interpreter is None when the title is just the name."""
    argv = [a for a in p.cmdline if a]
    exe_name = os.path.basename(p.exe) or p.name
    if len(argv) == 1 and " " in argv[0] and not os.path.exists(argv[0]):
        # the process rewrote its title ("npm exec backlog-mcp-server")
        return argv[0], None
    if not argv or not INTERPRETERS.match(os.path.basename(argv[0]) if argv else "") \
            and not INTERPRETERS.match(exe_name):
        return p.name, None
    interp = os.path.basename(argv[0]) or exe_name
    fam = _family(interp if INTERPRETERS.match(interp) else exe_name)
    if fam in ("npx", "uvx", "uv"):
        # npx foo / uvx foo / uv run foo / uv tool run foo
        args = [a for a in argv[1:] if not a.startswith("-")]
        if fam == "uv":
            while args and args[0] in ("run", "tool"):
                args = args[1:]
        if args:
            return _script_title(args[0]), interp
        return p.name, None
    value_opts = _VALUE_OPTS.get(fam, set())
    args = argv[1:]
    i = 0
    while i < len(args):
        a = args[i]
        if fam == "python" and a == "-m" and i + 1 < len(args):
            mod = args[i + 1]
            return (mod.split(".")[0] if mod.count(".") >= 2 else mod), interp
        if fam == "python" and a.startswith("-m") and len(a) > 2:
            return a[2:], interp
        if fam == "java" and a == "-jar" and i + 1 < len(args):
            return os.path.basename(args[i + 1]), interp
        if a in ("-c", "-e", "--eval", "-p", "--print"):
            return f"{interp} {a}", None
        if a in value_opts:
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        if fam == "java":
            return a.rsplit(".", 1)[-1], interp          # main class
        return _script_title(a), interp
    return p.name, None


def read_cgroup(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cgroup") as f:
            for line in f:
                if line.startswith("0::"):
                    return line[3:].strip()
    except OSError:
        pass
    return ""


def read_cwd(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return ""


def short_path(path: str) -> str:
    home = os.path.expanduser("~")
    if path == home:
        return "~"
    if path.startswith(home + "/"):
        return "~" + path[len(home):]
    return path


def folder_name(path: str) -> str:
    """Last component, "~" for home: "health_system_backend_renew"."""
    sp = short_path(path)
    return sp if sp in ("~", "/") else os.path.basename(sp.rstrip("/"))


def docker_names() -> dict[str, str]:
    """Full container id -> name. Empty if docker is missing or not allowed."""
    try:
        r = subprocess.run(["docker", "ps", "--no-trunc", "--format", "{{.ID}}\t{{.Names}}"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    out = {}
    for line in r.stdout.splitlines():
        cid, _, name = line.partition("\t")
        if cid and name:
            out[cid] = name
    return out


class Describer:
    CWD_TTL = 10.0
    DOCKER_TTL = 30.0

    def __init__(self, cgroup_reader=read_cgroup, cwd_reader=read_cwd, docker_lookup=docker_names,
                 apps: dict | None = None):
        self._read_cgroup = cgroup_reader
        self._read_cwd = cwd_reader
        self._docker_lookup = docker_lookup
        self._apps = apps
        self._cg: dict[tuple, str] = {}
        self._cwd: dict[tuple, tuple[float, str]] = {}
        self._titles: dict[tuple, tuple[str, str | None]] = {}
        self._docker: dict[str, str] = {}
        self._docker_at = 0.0
        self._docker_busy = False
        self.procs: dict[int, ProcInfo] = {}

    # --------------------------------------------------------------- caches
    def begin(self, procs: dict[int, ProcInfo]) -> None:
        """Call once per snapshot before asking about its processes."""
        self.procs = procs
        alive = {p.key for p in procs.values()}
        for cache in (self._cg, self._cwd, self._titles):
            for k in [k for k in cache if k not in alive]:
                del cache[k]
        if any(_DOCKER.search(self.cgroup(p)) for p in procs.values()):
            self._refresh_docker()

    def _refresh_docker(self) -> None:
        if self._docker_busy or time.monotonic() - self._docker_at < self.DOCKER_TTL:
            return
        self._docker_busy = True

        def work():
            try:
                self._docker = self._docker_lookup() or self._docker
            finally:
                self._docker_at = time.monotonic()
                self._docker_busy = False
        if self._docker_lookup is docker_names:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()      # injected lookups (tests) run inline

    @property
    def apps(self) -> dict:
        if self._apps is None:
            from termdeck.monitor.grouping import desktop_apps
            self._apps = desktop_apps()
        return self._apps

    def cgroup(self, p: ProcInfo) -> str:
        cg = self._cg.get(p.key)
        if cg is None:
            cg = self._cg[p.key] = self._read_cgroup(p.pid)
        return cg

    def cwd(self, p: ProcInfo) -> str:
        if not p.mine:
            return ""
        hit = self._cwd.get(p.key)
        now = time.monotonic()
        if hit is None or now - hit[0] > self.CWD_TTL:
            hit = self._cwd[p.key] = (now, self._read_cwd(p.pid))
        return hit[1]

    def title(self, p: ProcInfo) -> tuple[str, str | None]:
        t = self._titles.get(p.key)
        if t is None:
            t = self._titles[p.key] = program_title(p)
        return t

    # --------------------------------------------------------------- facts
    def app_name(self, app_id: str) -> str:
        from termdeck.monitor.grouping import app_for_id
        app = app_for_id(app_id, self.apps)
        return app.name if app else app_id.rsplit(".", 1)[-1]

    def container_id(self, p: ProcInfo) -> str | None:
        m = _DOCKER.search(self.cgroup(p))
        if m:
            return m.group(1)
        # the shim that runs a container lives in containerd.service, but names it in argv
        if p.name.startswith("containerd-shim") and "-id" in p.cmdline:
            i = p.cmdline.index("-id")
            if i + 1 < len(p.cmdline):
                return p.cmdline[i + 1]
        return None

    def container_name(self, cid: str) -> str:
        return self._docker.get(cid) or cid[:12]

    def host(self, p: ProcInfo) -> Host:
        cid = self.container_id(p)
        if cid:
            return Host("docker", cid, f"Docker: {self.container_name(cid)}")
        cg = self.cgroup(p)
        m = _TERMINAL_SLICE.search(cg)
        if m:
            return Host("terminal", m.group(1), self.app_name(m.group(1)))
        m = _APP_SCOPE.search(cg)
        if m:
            name = m.group(1).replace("\\x2d", "-")
            return Host("app", name, self.app_name(name))
        m = _SERVICE.search(cg)
        if m:
            unit = m.group(1)
            if "/user@" in cg:
                return Host("user-service", unit, f"dịch vụ người dùng {unit}")
            if cg.startswith("/system.slice/"):
                return Host("service", unit, f"dịch vụ hệ thống {unit}")
        if cg.startswith("/init.scope") or p.pid in (1, 2) or p.ppid == 2:
            return Host("service", "kernel", "hệ thống")
        return NO_HOST

    def interactive_shell(self, p: ProcInfo) -> bool:
        return p.name in SHELLS and bool(p.terminal)

    def job_root(self, p: ProcInfo) -> ProcInfo | None:
        """The command typed into the outermost interactive shell above `p`, if any."""
        root = None
        cur, depth = p, 0
        while cur is not None and depth < 64:
            parent = self.procs.get(cur.ppid)
            if parent is None:
                break
            if self.interactive_shell(parent) and not self.interactive_shell(cur):
                root = cur
            cur = parent
            depth += 1
        return root

    # ----------------------------------------------------------- rendering
    def where(self, p: ProcInfo, cwd_of: ProcInfo | None = None) -> str:
        """Host, plus the job's working directory when there is a job:
        "GNOME Terminal · ~/Documents/unity". Desktop apps get no directory."""
        parts = []
        h = self.host(p)
        if cwd_of is not None and h.kind not in ("docker", "service"):
            d = self.cwd(cwd_of)
            if d and d != "/":
                parts.append(folder_name(d))      # the project name is what tells jobs apart
        if h.name:
            parts.append(h.name)
        return " · ".join(parts)

    def subtitle(self, p: ProcInfo, group_root: ProcInfo | None = None,
                 group_host: str | None = None) -> str:
        """Second line under a process row.

        Inside a group, facts the group header already shows are left out."""
        parts = []
        _title, interp = self.title(p)
        if interp:
            parts.append(interp)
        root = self.job_root(p)
        if root is not None and root.pid != p.pid and (group_root is None or root.pid != group_root.pid):
            parts.append(f"từ {self.title(root)[0]}")
        if group_root is None and group_host is None:
            w = self.where(p, cwd_of=root)
            if w:
                parts.append(w)
        elif group_root is not None and p.pid != group_root.pid:
            # show the directory only when it differs from the job's
            d, rd = self.cwd(p), self.cwd(group_root)
            if d and d != rd and d != "/":
                parts.append(folder_name(d))
        return " · ".join(parts)
