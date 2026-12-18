"""Smoke test of the built TermDeck.exe (run by CI on Windows).

    python packaging/windows/smoke.py <path to TermDeck.exe> [--window] [--shot FILE]

Without --window: starts the exe as a server only and drives it like the UI
would (HTTP + WebSocket): app info, a real terminal that runs a command, the
disk list. With --window: starts it normally and checks that the WebView2
window process appears and nothing crashed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import aiohttp
import psutil

TOKEN = "smoke-token"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def drive(port: int) -> None:
    base = f"http://127.0.0.1:{port}"
    origin = {"Origin": base}
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        async with s.get(f"{base}/?t={TOKEN}") as r:
            assert r.status == 200, r.status
            assert "TermDeck" in await r.text()
        async with s.get(f"{base}/static/js/main.js") as r:
            assert r.status == 200, "static files are missing from the build"
        async with s.ws_connect(f"{base}/ws", headers=origin) as ws:
            n = 0

            async def rpc(method, **params):
                nonlocal n
                n += 1
                await ws.send_str(json.dumps({"id": n, "method": method, "params": params}))
                while True:
                    msg = json.loads((await ws.receive(timeout=60)).data)
                    if msg.get("id") == n:
                        assert "error" not in msg, msg
                        return msg["result"]

            info = await rpc("app.info")
            print("platform:", info["platform"], "| shells:", [x["id"] for x in info["shells"]],
                  "| ssh:", info["ssh"], "| keyring:", info["keyring"])
            assert info["platform"] == "windows" and info["shells"]
            parts = await rpc("disk.partitions")
            print("drives:", [p["mount"] for p in parts])
            assert parts
            failed = []
            for shell in ("powershell", "cmd"):
                term = await rpc("term.create", shell=shell, cols=120, rows=30)
                async with s.ws_connect(f"{base}/pty/{term['id']}", headers=origin) as pty:
                    out, sent, start = b"", False, time.time()
                    want = f"smoke-{shell}-ok".encode()
                    while time.time() < start + 40 and out.count(want) < 2:
                        if not sent and time.time() > start + 3:
                            await pty.send_str("echo smoke-%s-ok\r" % shell)
                            sent = True
                        try:
                            m = await pty.receive(timeout=1)
                        except asyncio.TimeoutError:
                            continue
                        if m.type != aiohttp.WSMsgType.BINARY:
                            continue
                        out += m.data
                        # answer the questions a real terminal (xterm.js) answers
                        if b"\x1b[c" in m.data or b"\x1b[0c" in m.data:
                            await pty.send_str("\x1b[?1;2c")
                        if b"\x1b[6n" in m.data:
                            await pty.send_str("\x1b[1;1R")
                    ok = out.count(want) >= 2
                    print(f"terminal ({shell}):", "ok" if ok else f"NO ECHO, got {out[-600:]!r}")
                    if not ok:
                        failed.append(shell)
                        print("  terms:", await rpc("term.list"))
                await rpc("term.close", id=term["id"])
            assert not failed, f"terminals without echo: {failed}"
            groups = await rpc("clean.scan")
            print("cleaner groups:", [(g["name"], g["size"]) for g in groups])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("exe")
    ap.add_argument("--window", action="store_true")
    ap.add_argument("--shot", default="")
    a = ap.parse_args()
    exe = str(Path(a.exe).resolve())
    if a.window:
        proc = subprocess.Popen([exe])
        ok = False
        try:
            deadline = time.time() + 60
            while time.time() < deadline and proc.poll() is None:
                kids = [c.name().lower() for c in psutil.Process(proc.pid).children(recursive=True)]
                if "msedgewebview2.exe" in kids:
                    ok = True
                    break
                time.sleep(1)
            time.sleep(8)                                     # let the page load
            if a.shot:
                try:
                    from PIL import ImageGrab
                    ImageGrab.grab().save(a.shot)
                except Exception as e:                        # noqa: BLE001
                    print("no screenshot:", e)
            alive = proc.poll() is None
            log = Path(os.environ["LOCALAPPDATA"]) / "TermDeck" / "state" / "termdeck.log"
            text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
            print("window process started:", ok, "| still running:", alive)
            print("log:", text[-2000:] or "(empty)")
            assert ok and alive and "Traceback" not in text
        finally:
            for c in psutil.Process(proc.pid).children(recursive=True) if proc.poll() is None else []:
                try:
                    c.kill()
                except psutil.Error:
                    pass
            proc.kill()
        return 0
    def run(cmd, label):
        port = free_port()
        print(f"--- {label}", flush=True)
        proc = subprocess.Popen([*cmd, "--no-window", "--port", str(port), "--token", TOKEN])
        try:
            deadline = time.time() + 60
            while time.time() < deadline:
                try:
                    socket.create_connection(("127.0.0.1", port), 0.5).close()
                    break
                except OSError:
                    assert proc.poll() is None, f"{label} exited at start"
                    time.sleep(0.3)
            asyncio.run(drive(port))
        finally:
            proc.kill()

    names = ("conpty", "openconsole", "winpty")
    print("pty files in the build:", sorted(
        str(f.relative_to(Path(exe).parent)) for f in Path(exe).parent.rglob("*")
        if f.is_file() and any(n in f.name.lower() for n in names)), flush=True)
    try:
        run([exe], "built exe")
    except AssertionError:
        # tell a packaging problem apart from a problem in the program itself
        import importlib.metadata as md
        print("pywinpty", md.version("pywinpty"), flush=True)
        log = Path(os.environ.get("LOCALAPPDATA", "")) / "TermDeck" / "state" / "termdeck.log"
        if log.exists():
            print("log:", log.read_text(encoding="utf-8", errors="replace")[-3000:])
        root = str(Path(__file__).resolve().parents[2])
        os.chdir(root)
        for py, label in ((sys.executable, "source, python.exe"),
                          (sys.executable.replace("python.exe", "pythonw.exe"), "source, pythonw.exe")):
            try:
                run([py, "-m", "termdeck.web"], label)
            except Exception as e:                            # noqa: BLE001
                print(f"{label}: FAILED {e}", flush=True)
        raise
    print("smoke test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
