"""End-to-end tests of the web edition: a real server, a real browser (Chromium
through Playwright), a real shell in a real pty. Skipped when the web
dependencies are not installed (the GTK app's test run does not need them)."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

try:
    import aiohttp  # noqa: F401
    from playwright import sync_api
except ImportError:                       # GTK-only environment: leave these tests out
    sync_api = None
    collect_ignore_glob = ["test_*.py"]

sys.path.insert(0, str(Path(__file__).resolve().parent))
from webhelpers import TOKEN, WINDOWS, free_port  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[2]
SHOTS = Path(os.environ.get("TERMDECK_SHOTS", ROOT / "build" / "shots"))


class Server:
    def __init__(self, home: Path):
        self.home = home
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.url = f"{self.base}/?t={TOKEN}"
        env = dict(os.environ)
        env.update({
            "HOME": str(home), "USERPROFILE": str(home),
            "APPDATA": str(home / "AppData" / "Roaming"),
            "LOCALAPPDATA": str(home / "AppData" / "Local"),
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".state"),
            "XDG_DATA_HOME": str(home / ".local" / "share"), "XDG_CACHE_HOME": str(home / ".cache"),
            "TERMDECK_WEB_NO_OPEN": "1", "TERMDECK_WEB_SECRETS": "memory",
            "PYTHONPATH": str(ROOT), "PYTHONUNBUFFERED": "1", "HISTFILE": "",
        })
        if not WINDOWS:
            env["SHELL"] = "/bin/bash"
        self.log = open(home / "server.log", "w")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "termdeck.web", "--no-window", "--port", str(self.port),
             "--token", TOKEN], cwd=str(home), env=env, stdout=self.log, stderr=subprocess.STDOUT)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.3).close()
                return
            except OSError:
                if self.proc.poll() is not None:
                    break
                time.sleep(0.1)
        raise RuntimeError("server did not start:\n" + (home / "server.log").read_text())

    def stop(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()


@pytest.fixture(scope="session")
def home(tmp_path_factory) -> Path:
    h = tmp_path_factory.mktemp("home")
    for d in ("Downloads", "AppData/Roaming", "AppData/Local/Temp", ".config", ".ssh"):
        (h / d).mkdir(parents=True, exist_ok=True)
    return h


@pytest.fixture(scope="session")
def server(home):
    s = Server(home)
    yield s
    s.stop()


@pytest.fixture(scope="session")
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(server, browser, request):
    # bypass_csp lets the test harness evaluate strings; the app itself keeps its strict CSP
    ctx = browser.new_context(viewport={"width": 1360, "height": 860}, bypass_csp=True,
                              permissions=["clipboard-read", "clipboard-write"])
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.goto(server.url)
    pg.wait_for_selector("html[data-ready='1']", timeout=30000)
    pg.wait_for_selector(".term-pane .xterm-screen")
    yield pg
    SHOTS.mkdir(parents=True, exist_ok=True)
    try:
        pg.screenshot(path=str(SHOTS / f"{request.node.name}.png"))
    except Exception:
        pass
    # leave no tabs behind for the next test
    try:
        pg.evaluate("Promise.all(window.termdeck.tabs.map(t => window.termdeck.rpc('term.close', {id: t.id})))")
    except Exception:
        pass
    ctx.close()
    assert not errors, f"page errors: {errors}"
