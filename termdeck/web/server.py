"""TermDeck web edition: a local server the window (WebView2 on Windows) talks to.

  GET  /              the single page UI (static files)
  WS   /ws            JSON RPC  {id, method, params} -> {id, result | error}
                      and events {event, data} pushed by the server
  WS   /pty/<id>      one terminal: bytes out, keystrokes in

The server listens on 127.0.0.1 only. Every request must carry the session
token (handed over once in the start URL, then kept in an HttpOnly cookie),
name this server in its Host header, and, for WebSockets, come from this
server's own origin. A page on another site therefore cannot reach it.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import socket
import stat as stat_mod
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from aiohttp import WSMsgType, web

from termdeck import __version__ as VERSION
from termdeck import paths
from termdeck.cleaner import engine as cleaner_engine
from termdeck.cleaner.engine import CleanerEngine
from termdeck.cleaner.rules import HELPER, LEVEL_HINT, LEVEL_LABEL, make_rules
from termdeck.config import Config
from termdeck.events import EventBus
from termdeck.monitor import disk as diskmod
from termdeck.ssh import transfers as xfer
from termdeck.ssh.hosts import Host, HostStore
from termdeck.ssh.sftp import SftpError
from termdeck.terminal import links
from termdeck.themes_data import ACCENTS, ADWAITA_DARK, ADWAITA_LIGHT, TANGO, THEMES
from termdeck.web import procs, pty_backend, sshfs
from termdeck.web.secrets_store import make_keyring

WINDOWS = os.name == "nt"
STATIC = Path(__file__).resolve().parent / "static"
SCROLLBACK_BYTES = 400_000
PASSWORD_PROMPT = re.compile(r"(password|passphrase)[^\r\n]{0,80}:\s*$", re.I)
# ConPTY decorates output with cursor/colour sequences; drop them before matching
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")


class RpcError(Exception):
    pass


class Term:
    def __init__(self, app: "App", tid: str, argv: list[str], cwd: str, title: str, kind: str,
                 cols: int, rows: int, host_id: str = "", secret: str | None = None):
        self.app, self.id, self.argv, self.cwd = app, tid, argv, cwd
        self.title, self.kind, self.host_id = title, kind, host_id
        self.cols, self.rows = cols, rows
        self.buffer = bytearray()
        self.clients: set[web.WebSocketResponse] = set()
        self.secret = secret                 # typed once at the first password prompt
        self.started = time.time()
        self.ssh_cmd: tuple | None = None    # cmdline of the ssh seen inside this tab
        self.target: sshfs.Target | None = None
        self.exit_code: int | None = None
        self.pty = pty_backend.spawn(argv, cwd, pty_backend.terminal_env(), cols, rows)
        threading.Thread(target=self._read, name=f"pty-{tid}", daemon=True).start()

    def _read(self) -> None:
        loop = self.app.loop
        while True:
            data = self.pty.read()
            if not data:
                break
            loop.call_soon_threadsafe(self.feed, data)
        for _ in range(20):                  # give the child a moment to report its exit code
            if not self.pty.alive:
                break
            time.sleep(0.05)
        loop.call_soon_threadsafe(self.ended)

    def feed(self, data: bytes) -> None:
        self.buffer += data
        if len(self.buffer) > SCROLLBACK_BYTES:
            del self.buffer[: len(self.buffer) - SCROLLBACK_BYTES]
        for ws in list(self.clients):
            asyncio.ensure_future(self._send(ws, data))
        if self.secret and time.time() - self.started < 90:
            tail = ANSI.sub("", self.buffer[-400:].decode("utf-8", "replace"))
            if PASSWORD_PROMPT.search(tail[-200:]):
                secret, self.secret = self.secret, None
                self.pty.write(secret.encode() + b"\r")

    async def _send(self, ws: web.WebSocketResponse, data: bytes) -> None:
        try:
            await ws.send_bytes(data)
        except Exception:
            self.clients.discard(ws)

    def ended(self) -> None:
        if self.exit_code is None:
            self.exit_code = self.pty.exit_code if self.pty.exit_code is not None else 0
            self.app.emit("term.exit", {"id": self.id, "code": self.exit_code})

    def close(self) -> None:
        self.pty.kill()
        for ws in list(self.clients):
            asyncio.ensure_future(ws.close())

    def to_json(self) -> dict:
        return {"id": self.id, "title": self.title, "kind": self.kind, "host_id": self.host_id,
                "alive": self.exit_code is None, "exit": self.exit_code,
                "target": self.target.to_json() if self.target else None}


class App:
    def __init__(self, token: str | None = None):
        self.token = token or secrets.token_urlsafe(24)
        self.port = 0
        self.loop: asyncio.AbstractEventLoop | None = None
        self.pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="td")
        self.config = Config()
        self.keyring = make_keyring()
        self.hosts = HostStore(keyring=self.keyring)
        self.terms: dict[str, Term] = {}
        self.controls: set[web.WebSocketResponse] = set()
        self.sampler = procs.Sampler()
        self.monitor_watchers = 0
        self.scanner: diskmod.DiskScanner | None = None
        self.scan_result: diskmod.ScanResult | None = None
        self.clean_engine: CleanerEngine | None = None
        self.clean_items: dict[str, object] = {}
        self.asks: dict[str, tuple[threading.Event, list]] = {}
        self.connector = sshfs.Connector(ask=self.ask_password, secret_for=self.secret_for)
        self.browse: dict[str, sshfs.ParamikoSession] = {}
        self.browse_lock = threading.Lock()
        self.bus = EventBus()
        self.bus.subscribe("transfer", self.on_transfer)
        self._job_sent: dict[str, tuple[float, str]] = {}
        self._tmp_uploads: dict[str, str] = {}      # job id -> temp folder of a dropped file
        self.queue = xfer.TransferQueue(
            bus=self.bus, parallel=int(self.config.get("ssh", "parallel")),
            resolver=self.resolve_conflict,
            session_factory=lambda _args, key: self.connector.open(key))
        self.no_open = bool(os.environ.get("TERMDECK_WEB_NO_OPEN"))
        self.on_quit = None

    # ------------------------------------------------------------ plumbing
    def emit(self, event: str, data=None) -> None:
        """Push an event to every window. Safe from any thread."""
        msg = json.dumps({"event": event, "data": data}, default=str)

        def send():
            for ws in list(self.controls):
                asyncio.ensure_future(self._safe_send(ws, msg))
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            send()
        elif self.loop is not None:
            self.loop.call_soon_threadsafe(send)

    async def _safe_send(self, ws, msg: str) -> None:
        try:
            await ws.send_str(msg)
        except Exception:
            self.controls.discard(ws)

    async def run(self, fn, *args):
        return await self.loop.run_in_executor(self.pool, fn, *args)

    def ask(self, kind: str, payload: dict, timeout: float = 300):
        """Ask the window a question from a worker thread and wait for the answer."""
        aid = uuid.uuid4().hex[:10]
        ev, box = threading.Event(), []
        self.asks[aid] = (ev, box)
        self.emit("ask", {"id": aid, "kind": kind, **payload})
        ev.wait(timeout)
        self.asks.pop(aid, None)
        return box[0] if box else None

    def ask_password(self, prompt: str):
        return self.ask("password", {"text": prompt})

    def secret_for(self, target: sshfs.Target):
        host = self.hosts.get(target.host_id) if target.host_id else None
        if host is None:
            host = self.hosts.find_matching(target.user, target.hostname, target.port,
                                            target.destination)
        if host is not None and host.save_secret:
            return self.keyring.lookup(host.id)
        return None

    def resolve_conflict(self, job, _info):
        ans = self.ask("conflict", {"name": job.name, "target": job.target,
                                    "direction": job.direction}, timeout=600)
        if not isinstance(ans, dict):
            return xfer.SKIP, False
        decision = ans.get("decision")
        if decision not in (xfer.OVERWRITE, xfer.SKIP, xfer.BOTH, xfer.CANCEL_ALL):
            decision = xfer.SKIP
        return decision, bool(ans.get("apply_all"))

    # ------------------------------------------------------------- web app
    def make_app(self) -> web.Application:
        @web.middleware
        async def guard(request: web.Request, handler):
            host = request.headers.get("Host", "")
            if host not in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
                return web.Response(status=403, text="forbidden")
            if request.path == "/" and request.query.get("t") == self.token:
                resp = web.HTTPFound("/")
                resp.set_cookie("td", self.token, httponly=True, samesite="Strict")
                return resp
            if not secrets.compare_digest(request.cookies.get("td", ""), self.token):
                return web.Response(status=403, text="forbidden")
            if request.headers.get("Upgrade", "").lower() == "websocket":
                origin = request.headers.get("Origin", "")
                if origin not in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"):
                    return web.Response(status=403, text="forbidden")
            resp = await handler(request)
            resp.headers["Cache-Control"] = "no-store"
            resp.headers["X-Content-Type-Options"] = "nosniff"
            return resp

        app = web.Application(middlewares=[guard], client_max_size=1024 ** 2)
        app.router.add_get("/", self.index)
        app.router.add_get("/ws", self.ws_control)
        app.router.add_get("/pty/{id}", self.ws_pty)
        app.router.add_post("/upload", self.http_upload)
        app.router.add_static("/static/", STATIC)
        app.on_startup.append(self.on_startup)
        app.on_cleanup.append(self.on_cleanup)
        return app

    async def index(self, _request):
        return web.FileResponse(STATIC / "index.html")

    async def http_upload(self, request: web.Request):
        """A file dropped on the Files panel: stream it to a private temp folder,
        then hand it to the transfer queue. The temp copy goes away afterwards."""
        key, rdir = request.query.get("key", ""), request.query.get("dir", "")
        name = os.path.basename(request.query.get("name", "").replace("\\", "/"))
        t = self.connector.targets.get(key)
        if t is None or not rdir or not name or name in (".", ".."):
            return web.Response(status=400, text="Thiếu thông tin nơi nhận.")
        tmp = paths.ensure(paths.state_dir() / "upload-tmp" / uuid.uuid4().hex[:10])
        dest = tmp / name
        try:
            with open(dest, "wb") as f:
                async for chunk in request.content.iter_chunked(256 * 1024):
                    f.write(chunk)
        except OSError as e:
            return web.Response(status=500, text=e.strerror or str(e))
        jobs = await self.run(self.queue.upload, [str(dest)], rdir, [], key, t.label)
        self._tmp_uploads[jobs[0].id] = str(tmp)
        return web.Response(text="ok")

    async def on_startup(self, _app) -> None:
        self.loop = asyncio.get_running_loop()
        self._tasks = [asyncio.ensure_future(self.stats_loop()),
                       asyncio.ensure_future(self.ssh_loop())]

    async def on_cleanup(self, _app) -> None:
        for t in self._tasks:
            t.cancel()
        self.shutdown()

    def shutdown(self) -> None:
        for t in list(self.terms.values()):
            t.pty.kill()
        if self.scanner:
            self.scanner.cancel()
        with self.browse_lock:
            for s in self.browse.values():
                s.close()
            self.browse.clear()

    async def ws_control(self, request):
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=8 * 1024 ** 2)
        await ws.prepare(request)
        self.controls.add(ws)
        watching = False
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    req = json.loads(msg.data)
                except ValueError:
                    continue
                if req.get("method") == "mon.watch":
                    want = bool((req.get("params") or {}).get("on"))
                    if want != watching:
                        watching = want
                        self.monitor_watchers += 1 if want else -1
                asyncio.ensure_future(self.dispatch(ws, req))
        finally:
            self.controls.discard(ws)
            if watching:
                self.monitor_watchers -= 1
        return ws

    async def dispatch(self, ws, req: dict) -> None:
        rid, method, params = req.get("id"), str(req.get("method", "")), req.get("params") or {}
        fn = getattr(self, "rpc_" + method.replace(".", "_"), None)
        out: dict = {"id": rid}
        if fn is None:
            out["error"] = f"Không có lệnh {method}"
        else:
            try:
                out["result"] = await fn(params)
            except (RpcError, SftpError) as e:
                out["error"] = str(e)
            except OSError as e:
                out["error"] = e.strerror or str(e)
            except Exception as e:
                import traceback
                traceback.print_exc()
                out["error"] = f"{e.__class__.__name__}: {e}"
        await self._safe_send(ws, json.dumps(out, default=str))

    async def ws_pty(self, request):
        term = self.terms.get(request.match_info["id"])
        if term is None:
            return web.Response(status=404)
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=4 * 1024 ** 2)
        await ws.prepare(request)
        if term.buffer:
            await ws.send_bytes(bytes(term.buffer))
        term.clients.add(ws)
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    term.pty.write(msg.data.encode("utf-8"))
                elif msg.type == WSMsgType.BINARY:
                    term.pty.write(msg.data)
        finally:
            term.clients.discard(ws)
        return ws

    # ---------------------------------------------------------- background
    async def stats_loop(self) -> None:
        import psutil
        while True:
            try:
                if self.monitor_watchers > 0:
                    s = await self.run(self.sampler.sample)
                    per_core = bool(self.config.get("monitor", "cpu_per_core"))
                    groups = await self.run(procs.grouped, s, per_core)
                    stats = {"cpu": s.cpu, "ncpu": s.ncpu, "mem_used": s.mem_used,
                             "mem_total": s.mem_total, "swap_used": s.swap_used,
                             "swap_total": s.swap_total, "disk_used": s.disk_used,
                             "disk_total": s.disk_total, "disk_path": s.disk_path}
                    self.emit("mon.sample", {"stats": stats, "groups": groups,
                                             "count": len(s.procs), "me": procs.ME})
                else:
                    vm = psutil.virtual_memory()
                    drive = procs.system_drive()
                    try:
                        du = psutil.disk_usage(drive)
                        used, total = du.used, du.total
                    except OSError:
                        used = total = 0
                    stats = {"cpu": psutil.cpu_percent(None), "ncpu": self.sampler.ncpu,
                             "mem_used": vm.total - vm.available, "mem_total": vm.total,
                             "disk_used": used, "disk_total": total, "disk_path": drive}
                self.emit("stats", stats)
            except asyncio.CancelledError:
                raise
            except Exception:
                import traceback
                traceback.print_exc()
            await asyncio.sleep(max(1.0, float(self.config.get("monitor", "interval"))))

    async def ssh_loop(self) -> None:
        """Notice which host each terminal is talking to, so Files can follow it."""
        while True:
            await asyncio.sleep(1.5)
            for term in list(self.terms.values()):
                if term.exit_code is not None:
                    if term.target is not None:
                        term.target, term.ssh_cmd = None, None
                        self.emit("term.ssh", {"id": term.id, "target": None})
                    continue
                try:
                    found = await self.run(sshfs.ssh_under, term.pty.pid)
                    cmd = tuple(found[1]) if found else None
                    if cmd == term.ssh_cmd:
                        continue
                    term.ssh_cmd = cmd
                    target = await self.run(sshfs.target_from_cmdline, list(cmd)) if cmd else None
                    if target is not None:
                        target.host_id = term.host_id
                        self.connector.remember(target)
                        if (term.kind == "shell" and self.config.get("ssh", "capture_typed_hosts")):
                            entry = self.hosts.capture(target.user, target.hostname, target.port,
                                                       target.destination)
                            if entry:
                                self.emit("hosts.changed")
                    term.target = target
                    self.emit("term.ssh", {"id": term.id,
                                           "target": target.to_json() if target else None})
                except asyncio.CancelledError:
                    raise
                except Exception:
                    import traceback
                    traceback.print_exc()

    def on_transfer(self, job) -> None:
        if job is None:
            self.emit("files.jobs", self.jobs_json())
            return
        now = time.time()
        last = self._job_sent.get(job.id)
        if last and last[1] == job.state and now - last[0] < 0.25:
            return
        self._job_sent[job.id] = (now, job.state)
        if not job.active and job.id in self._tmp_uploads:
            import shutil
            shutil.rmtree(self._tmp_uploads.pop(job.id), ignore_errors=True)
        self.emit("files.job", self.job_json(job))

    @staticmethod
    def job_json(j) -> dict:
        return {"id": j.id, "direction": j.direction, "name": j.name, "local": j.local,
                "remote": j.remote, "host": j.host_label, "size": j.size,
                "done": (sum(c.done_bytes for c in j.children) if j.is_dir else j.done_bytes),
                "state": j.state, "error": j.error, "speed": j.speed, "fraction": j.fraction,
                "is_dir": j.is_dir, "files": len(j.children)}

    def jobs_json(self) -> list[dict]:
        return [self.job_json(j) for j in self.queue.jobs]

    # ================================================================= RPC
    async def rpc_app_info(self, _p):
        import getpass
        themes = []
        for t in THEMES.values():
            d = asdict(t)
            if not t.window:                       # the stock theme: plain dark
                d.update(window="#242424", sidebar="#303030", view="#1e1e1e", card="#363636",
                         fg="#ffffff", dim="#454545", accent="#3584e4",
                         term_fg=ADWAITA_DARK[0], term_bg=ADWAITA_DARK[1], palette=TANGO,
                         dark=True, name="Xám tối")
            themes.append(d)
        return {"version": VERSION, "platform": "windows" if WINDOWS else sys.platform,
                "home": str(Path.home()), "user": getpass.getuser(), "host": socket.gethostname(),
                "shells": pty_backend.available_shells(), "themes": themes,
                "accents": ACCENTS, "config": self.config.data, "sep": os.sep,
                "keyring": self.keyring.available(), "light": list(ADWAITA_LIGHT),
                "ssh": bool(pty_backend.ssh_program())}

    async def rpc_app_quit(self, _p):
        if self.on_quit:
            self.loop.call_later(0.1, self.on_quit)
        return True

    async def rpc_config_set(self, p):
        section, key = p.get("section"), p.get("key")
        if section not in self.config.data or key not in self.config.data[section]:
            raise RpcError("Thiết lập không tồn tại.")
        old = self.config.data[section][key]
        value = p.get("value")
        if isinstance(old, bool):
            value = bool(value)
        elif isinstance(old, int):
            value = int(value)
        elif isinstance(old, float):
            value = float(value)
        elif isinstance(old, str):
            value = str(value)
        self.config.set(section, key, value)
        if (section, key) == ("ssh", "parallel"):
            self.queue.parallel = max(1, value)
        self.emit("config", self.config.data)
        return self.config.data

    async def rpc_app_open(self, p):
        """Ctrl+click in a terminal, or "open" on a local file."""
        text = str(p.get("target", ""))
        if re.match(r"^(https?|ftp)://", text, re.I) or text.lower().startswith("mailto:"):
            target = text
        else:
            term = self.terms.get(p.get("term", ""))
            cwd = await self.run(self.term_cwd, term) if term else str(Path.home())
            found = links.resolve_local(text, cwd)
            if not found:
                raise RpcError(f"Không tìm thấy {text}")
            target = found[0]
        if not self.no_open:
            await self.run(open_external, target)
        return {"opened": target}

    @staticmethod
    def term_cwd(term: Term) -> str:
        import psutil
        try:
            return psutil.Process(term.pty.pid).cwd()
        except (psutil.Error, OSError):
            return term.cwd

    async def rpc_ask_reply(self, p):
        entry = self.asks.get(p.get("id", ""))
        if entry:
            entry[1].append(p.get("value"))
            entry[0].set()
        return True

    # ------------------------------------------------------------ terminals
    async def rpc_term_list(self, _p):
        return [t.to_json() for t in self.terms.values()]

    async def rpc_term_create(self, p):
        cols, rows = int(p.get("cols") or 80), int(p.get("rows") or 24)
        cwd = p.get("cwd") or str(Path.home())
        if not os.path.isdir(cwd):
            cwd = str(Path.home())
        secret, host_id, kind = None, "", "shell"
        if p.get("host_id"):
            host = self.hosts.get(p["host_id"])
            if host is None:
                raise RpcError("Host này không còn trong danh sách.")
            ssh = pty_backend.ssh_program()
            if not ssh:
                raise RpcError("Máy này chưa có OpenSSH client (ssh). Trên Windows: Settings → "
                               "Optional features → OpenSSH Client.")
            argv = [ssh, *self.hosts.ssh_argv(host)]
            rc = self.hosts.remote_command(host)
            if rc:
                argv = argv[:-1] + [rc[0], argv[-1], rc[1]]
            title, kind, host_id = host.label, "ssh", host.id
            if host.save_secret:
                secret = await self.run(self.keyring.lookup, host.id)
            self.hosts.touch(host.id)
        else:
            shell = p.get("shell") or self.config.get("terminal", "shell")
            argv = pty_backend.default_shell(shell)
            title = next((s["name"] for s in pty_backend.available_shells()
                          if s["argv"][0] == argv[0]), Path(argv[0]).stem)
        tid = uuid.uuid4().hex[:10]
        try:
            term = Term(self, tid, argv, cwd, title, kind, cols, rows, host_id, secret)
        except Exception as e:
            raise RpcError(f"Không mở được {argv[0]}: {e}") from e
        self.terms[tid] = term
        return term.to_json()

    async def rpc_term_resize(self, p):
        t = self.terms.get(p.get("id", ""))
        if t:
            t.cols, t.rows = int(p["cols"]), int(p["rows"])
            t.pty.resize(t.cols, t.rows)
        return True

    async def rpc_term_close(self, p):
        t = self.terms.pop(p.get("id", ""), None)
        if t:
            t.close()
        return True

    async def rpc_term_busy(self, p):
        """Programs still running inside a tab (asked before closing it)."""
        import psutil
        t = self.terms.get(p.get("id", ""))
        if not t or t.exit_code is not None:
            return []

        def names():
            try:
                kids = psutil.Process(t.pty.pid).children(recursive=True)
                return [k.name() for k in kids
                        if k.name().lower() not in ("conhost.exe", "openconsole.exe")]
            except psutil.Error:
                return []
        return await self.run(names)

    # -------------------------------------------------------------- monitor
    async def rpc_mon_watch(self, _p):
        return True                                  # counted in ws_control

    async def rpc_mon_end(self, p):
        targets = [(int(x["pid"]), float(x.get("started") or 0)) for x in p.get("procs", [])]
        return await self.run(procs.end_processes, targets, bool(p.get("force")))

    async def rpc_mon_end_admin(self, p):
        return await self.run(procs.end_as_admin, [int(x) for x in p.get("pids", [])],
                              bool(p.get("force")))

    # ----------------------------------------------------------------- disk
    async def rpc_disk_partitions(self, _p):
        parts = await self.run(diskmod.partitions)
        return [{"mount": x.mountpoint, "device": x.device, "fstype": x.fstype, "used": x.used,
                 "total": x.total, "percent": x.percent} for x in parts]

    def node_json(self, n: diskmod.Node) -> dict:
        return {"name": n.name, "path": n.path, "dir": n.is_dir, "size": n.size,
                "files": n.files, "unreadable": n.unreadable, "other": n.is_other,
                "mtime": n.mtime,
                "expandable": bool(n.is_dir and (n.children or n.top_files or n.other_count))}

    def scan_json(self, res: diskmod.ScanResult) -> dict:
        root = res.root
        return {"root": self.node_json(root),
                "children": [self.node_json(c) for c in root.sorted_children()[:300]],
                "largest": [{"size": s, "path": p} for s, p in res.largest[:100]],
                "types": sorted(([t, b, c] for t, (b, c) in res.by_type.items()),
                                key=lambda x: -x[1]),
                "unreadable": len(res.unreadable), "entries": res.entries, "done": res.done,
                "seconds": res.seconds}

    async def rpc_disk_scan(self, p):
        path = p.get("path") or str(Path.home())
        if not os.path.isdir(path):
            raise RpcError(f"Không có thư mục {path}")
        if self.scanner:
            self.scanner.cancel()
        scanner = None

        def progress(res):
            if self.scanner is scanner:
                self.scan_result = res
                self.emit("disk.progress", self.scan_json(res))

        def done(res):
            if self.scanner is scanner:
                self.scan_result = res
                self.emit("disk.done", {**self.scan_json(res), "cancelled": scanner.cancelled})
        scanner = self.scanner = diskmod.DiskScanner(path, progress, done, progress_every=0.5)
        self.scan_result = None
        scanner.start()
        return {"path": scanner.root_path}

    async def rpc_disk_cancel(self, _p):
        if self.scanner:
            self.scanner.cancel()
        return True

    async def rpc_disk_children(self, p):
        res = self.scan_result
        if res is None:
            return []
        node = res.root.find(p.get("path", ""))
        if node is None or not node.is_dir:
            return []
        return [self.node_json(c) for c in node.sorted_children()[:500]]

    async def rpc_disk_trash(self, p):
        """Move files or folders to the recycle bin."""
        targets = [str(x) for x in p.get("paths", [])]
        home = os.path.realpath(str(Path.home()))

        def work():
            from send2trash import send2trash
            removed, failed = [], []
            # a folder already covers what is inside it
            keep = [t for t in targets
                    if not any(t != o and t.startswith(o.rstrip(os.sep) + os.sep) for o in targets)]
            for t in keep:
                real = os.path.realpath(t)
                if diskmod.OTHER in t:
                    continue
                if cleaner_engine.is_blocked(real, home):
                    failed.append([t, "thư mục hệ thống, không xoá"])
                    continue
                try:
                    send2trash(t)
                    removed.append(t)
                except Exception as e:
                    failed.append([t, getattr(e, "strerror", None) or str(e)])
            res = self.scan_result
            freed = 0
            if res is not None:
                for t in removed:
                    node = res.root.find(t)
                    if node is not None and node.parent is not None:
                        freed += node.size
                        node.parent.remove_child(node)
                res.largest = [(s, pp) for s, pp in res.largest
                               if not any(pp == t or pp.startswith(t.rstrip(os.sep) + os.sep)
                                          for t in removed)]
            return {"removed": removed, "failed": failed, "freed": freed}
        out = await self.run(work)
        if self.scan_result is not None:
            out["scan"] = self.scan_json(self.scan_result)
        return out

    async def rpc_disk_reveal(self, p):
        path = str(p.get("path", ""))
        if not os.path.exists(path):
            raise RpcError("Không còn tồn tại.")
        if not self.no_open:
            await self.run(reveal, path)
        return True

    # -------------------------------------------------------------- cleaner
    async def rpc_clean_scan(self, _p):
        settings = dict(self.config.data["cleaner"])
        rules = [r for r in make_rules(settings) if r.method != HELPER]
        engine = self.clean_engine = CleanerEngine(rules)

        def progress(rule, i, n):
            self.emit("clean.progress", {"name": rule.name, "index": i, "total": n})
        found = await self.run(engine.scan, progress)
        self.clean_items = {}
        groups = []
        for rid in engine.order:
            items = found.get(rid)
            if not items:
                continue
            rule = engine.rules[rid]
            js = []
            for it in items:
                iid = uuid.uuid4().hex[:10]
                self.clean_items[iid] = it
                js.append({"id": iid, "label": it.label, "size": it.size, "detail": it.detail,
                           "checked": it.checked and not it.disabled_reason,
                           "disabled": it.disabled_reason, "path": it.path or ""})
            groups.append({"id": rid, "name": rule.name, "level": rule.level,
                           "level_label": LEVEL_LABEL[rule.level], "hint": LEVEL_HINT[rule.level],
                           "method": rule.method_label(), "description": rule.description,
                           "items": js, "size": sum(i["size"] for i in js)})
        return groups

    async def rpc_clean_run(self, p):
        if self.clean_engine is None:
            raise RpcError("Hãy quét trước.")
        items = [self.clean_items[i] for i in p.get("ids", []) if i in self.clean_items]
        if not items:
            return []

        def progress(rule, it):
            self.emit("clean.progress", {"name": f"{rule.name}: {it.label}", "index": 0, "total": 0})
        results = await self.run(lambda: self.clean_engine.clean(items, on_progress=progress))
        return [{"name": r.name, "freed": r.freed, "ok": r.ok, "errors": r.errors[:20],
                 "skipped": len(r.skipped)} for r in results]

    # ---------------------------------------------------------------- hosts
    def host_json(self, h: Host) -> dict:
        d = asdict(h)
        d.update(label=h.label, initials=h.initials(), target=h.target_string())
        return d

    async def rpc_hosts_list(self, _p):
        groups = [{"name": name, "hosts": [self.host_json(h) for h in hs]}
                  for name, hs in self.hosts.by_group()]
        return {"groups": groups, "names": list(self.hosts.groups),
                "unsaved": self.hosts.unsaved(),
                "candidates": await self.run(self.hosts.import_candidates),
                "keyring": self.keyring.available()}

    async def rpc_hosts_save(self, p):
        d = dict(p.get("host") or {})
        if not str(d.get("address", "")).strip():
            raise RpcError("Cần nhập địa chỉ máy chủ.")
        if not d.get("id"):
            d.pop("id", None)
        d["address"] = d["address"].strip()
        host = Host.from_dict(d)
        secret = p.get("secret")
        if host.save_secret and not self.keyring.available():
            host.save_secret = False
        await self.run(self.hosts.upsert, host, secret)
        self.emit("hosts.changed")
        return self.host_json(host)

    async def rpc_hosts_remove(self, p):
        await self.run(self.hosts.remove, p.get("id", ""))
        self.emit("hosts.changed")
        return True

    async def rpc_hosts_import(self, p):
        added = await self.run(self.hosts.import_ssh_config, list(p.get("aliases", [])))
        self.emit("hosts.changed")
        return len(added)

    async def rpc_hosts_unsaved(self, p):
        key = p.get("key", "")
        if p.get("action") == "save":
            self.hosts.save_unsaved(key)
        elif p.get("action") == "ignore":
            self.hosts.ignore(key)
        else:
            self.hosts.dismiss_unsaved(key)
        self.emit("hosts.changed")
        return True

    # ---------------------------------------------------------------- files
    def session(self, key: str) -> sshfs.ParamikoSession:
        with self.browse_lock:
            s = self.browse.get(key)
            if s is not None and s.alive:
                return s
        s = self.connector.open(key)
        with self.browse_lock:
            old = self.browse.get(key)
            if old is not None and old is not s:
                old.close()
            self.browse[key] = s
        return s

    async def rpc_files_connect(self, p):
        key = p.get("key", "")
        s = await self.run(self.session, key)
        t = self.connector.targets[key]
        start = s.home
        host = self.hosts.get(t.host_id) if t.host_id else None
        if host is not None and host.start_dir and not host.start_dir.startswith("~"):
            start = host.start_dir
        return {"home": s.home, "cwd": start, "label": t.label}

    async def rpc_files_list(self, p):
        key, path = p.get("key", ""), p.get("path") or "."

        def work():
            s = self.session(key)
            real = s.normalize(path)
            return {"path": real, "entries": [
                {"name": e.name, "path": e.path, "dir": e.is_dir, "link": e.is_link,
                 "size": e.size, "mtime": e.mtime, "perms": e.perms} for e in s.listdir(real)]}
        return await self.run(work)

    async def rpc_files_mkdir(self, p):
        await self.run(lambda: self.session(p["key"]).mkdir(p["path"]))
        return True

    async def rpc_files_rename(self, p):
        await self.run(lambda: self.session(p["key"]).rename(p["src"], p["dst"]))
        return True

    async def rpc_files_remove(self, p):
        def work():
            s = self.session(p["key"])
            for path in p.get("paths", []):
                if path in ("/", "", s.home):
                    raise RpcError("Không xoá thư mục gốc hoặc thư mục home.")
                s.remove(path)
        await self.run(work)
        return True

    async def rpc_files_upload(self, p):
        key = p["key"]
        t = self.connector.targets.get(key)
        if t is None:
            raise RpcError("Chưa kết nối máy này.")
        local = [x for x in p.get("local", []) if os.path.exists(x)]
        if not local:
            raise RpcError("Không có file nào để gửi.")
        await self.run(self.queue.upload, local, p["remote_dir"], [], key, t.label)
        return True

    async def rpc_files_download(self, p):
        key = p["key"]
        t = self.connector.targets.get(key)
        if t is None:
            raise RpcError("Chưa kết nối máy này.")
        local_dir = p.get("local_dir") or self.download_dir()
        os.makedirs(local_dir, exist_ok=True)
        items = [(i["path"], bool(i.get("dir")), int(i.get("size") or 0),
                  float(i.get("mtime") or 0)) for i in p.get("items", [])]

        def work():
            self.queue.download(items, local_dir, [], key, t.label, lister=self.session(key))
        await self.run(work)
        return {"local_dir": local_dir}

    def download_dir(self) -> str:
        return self.config.get("ssh", "download_dir") or str(Path.home() / "Downloads")

    async def rpc_files_jobs(self, _p):
        return self.jobs_json()

    async def rpc_files_cancel(self, p):
        for j in self.queue.jobs:
            if j.id == p.get("id"):
                self.queue.cancel(j)
        return True

    async def rpc_files_clear(self, _p):
        self.queue.clear_finished()
        return self.jobs_json()

    # ---------------------------------------------------------------- local
    async def rpc_local_list(self, p):
        path = p.get("path") or str(Path.home())

        def work():
            real = os.path.abspath(os.path.expanduser(path))
            out = []
            with os.scandir(real) as it:
                for e in it:
                    try:
                        st = e.stat()
                        is_dir = e.is_dir()
                    except OSError:
                        continue
                    out.append({"name": e.name, "path": e.path, "dir": is_dir,
                                "size": 0 if is_dir else st.st_size, "mtime": st.st_mtime,
                                "hidden": e.name.startswith(".") or bool(
                                    getattr(st, "st_file_attributes", 0) & 2)})
            out.sort(key=lambda x: (not x["dir"], x["name"].lower()))
            parent = os.path.dirname(real.rstrip(os.sep)) if real.rstrip(os.sep) else ""
            if parent == real or (WINDOWS and len(real.rstrip(os.sep)) <= 2):
                parent = ""
            return {"path": real, "parent": parent, "entries": out, "roots": local_roots(),
                    "downloads": self.download_dir()}
        return await self.run(work)

    async def rpc_local_mkdir(self, p):
        os.makedirs(p["path"], exist_ok=False)
        return True

    async def rpc_local_stat(self, p):
        out = []
        for path in p.get("paths", []):
            try:
                st = os.stat(path)
                out.append({"path": path, "dir": stat_mod.S_ISDIR(st.st_mode), "size": st.st_size})
            except OSError:
                pass
        return out


# ----------------------------------------------------------------- helpers --

def local_roots() -> list[str]:
    if WINDOWS:
        import psutil
        return [p.mountpoint for p in psutil.disk_partitions(all=False) if p.fstype]
    return ["/"]


def open_external(target: str) -> None:
    if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) and not re.match(r"^[a-z]:[\\/]", target, re.I):
        webbrowser.open(target)
    elif WINDOWS:
        os.startfile(target)                                    # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)


def reveal(path: str) -> None:
    """Show a file in the system file manager."""
    if WINDOWS:
        subprocess.Popen(["explorer.exe", "/select,", os.path.normpath(path)])
    else:
        open_external(path if os.path.isdir(path) else os.path.dirname(path))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ServerThread:
    """Runs the aiohttp app in its own thread so the window can own the main one."""

    def __init__(self, port: int = 0, token: str | None = None):
        self.app = App(token)
        self.app.port = port or free_port()
        self.ready = threading.Event()
        self._runner: web.AppRunner | None = None
        self.thread = threading.Thread(target=self._run, name="server", daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.app.port}/?t={self.app.token}"

    def start(self) -> "ServerThread":
        self.thread.start()
        self.ready.wait(15)
        return self

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.loop = loop
        self._runner = web.AppRunner(self.app.make_app(), access_log=None)
        loop.run_until_complete(self._runner.setup())
        site = web.TCPSite(self._runner, "127.0.0.1", self.app.port)
        loop.run_until_complete(site.start())
        self.ready.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(self._runner.cleanup())

    def stop(self) -> None:
        self.app.shutdown()
        if getattr(self, "loop", None):
            self.loop.call_soon_threadsafe(self.loop.stop)
