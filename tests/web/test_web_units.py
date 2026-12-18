"""Parts of the web edition that need no browser."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("aiohttp")

WINDOWS = os.name == "nt"


def test_pty_runs_a_program_and_reports_exit():
    from termdeck.web import pty_backend
    p = pty_backend.spawn([sys.executable, "-c", "print('pty-ok'); raise SystemExit(3)"],
                          os.getcwd(), pty_backend.terminal_env(), 80, 24)
    out = b""
    deadline = time.time() + 20
    while time.time() < deadline:
        chunk = p.read()
        if not chunk:
            break
        out += chunk
    assert b"pty-ok" in out
    for _ in range(100):
        if not p.alive:
            break
        time.sleep(0.05)
    assert p.exit_code == 3


def test_shell_list_has_a_usable_shell():
    from termdeck.web import pty_backend
    shells = pty_backend.available_shells()
    assert shells and all(os.path.exists(s["argv"][0]) for s in shells)
    if WINDOWS:
        assert {"powershell", "cmd"} <= {s["id"] for s in shells}
    assert pty_backend.default_shell("")[0] == shells[0]["argv"][0]


def test_saved_password_is_typed_once_at_the_prompt(tmp_path, monkeypatch):
    """A host saved with a password: the secret goes to the first password prompt only."""
    import asyncio

    from termdeck.web import server

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "c"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "s"))
    monkeypatch.setenv("TERMDECK_WEB_SECRETS", "memory")
    script = tmp_path / "fake_ssh.py"
    script.write_text(
        "import sys\n"
        "print('banner: enter your password please')\n"
        "sys.stdout.write(\"tester@host's password: \"); sys.stdout.flush()\n"
        "a = sys.stdin.readline().strip()\n"
        "sys.stdout.write(\"tester@host's password: \"); sys.stdout.flush()\n"
        "b = sys.stdin.readline().strip()\n"
        "print('FIRST=' + a + ' SECOND=' + b)\n")

    async def run():
        app = server.App("t")
        app.loop = asyncio.get_running_loop()
        term = server.Term(app, "x", [sys.executable, str(script)], str(tmp_path), "t", "ssh",
                           80, 24, secret="s3cret")
        for _ in range(100):
            await asyncio.sleep(0.05)
            if term.buffer.count(b"password: ") >= 2:
                break
        assert term.secret is None
        await asyncio.sleep(0.5)
        assert b"FIRST=" not in term.buffer           # the second prompt is left to the user
        term.pty.write(b"typed-by-user\r")
        for _ in range(100):
            await asyncio.sleep(0.05)
            if b"FIRST=" in term.buffer:
                break
        term.pty.kill()
        return bytes(term.buffer)
    import threading
    box: dict = {}

    def runner():
        try:
            box["out"] = asyncio.run(run())
        except BaseException as e:                      # noqa: BLE001
            box["err"] = e
    th = threading.Thread(target=runner)
    th.start()
    th.join(60)
    if "err" in box:
        raise box["err"]
    out = box["out"]
    assert b"FIRST=s3cret SECOND=typed-by-user" in out


def test_protected_processes_cannot_be_ended():
    from termdeck.web import procs
    s = procs.Sampler().sample()
    prot = procs.protected_pids(s.procs)
    assert os.getpid() in prot
    r = procs.end_processes([(os.getpid(), 0.0)])
    assert r["done"] == [] and r["failed"][0][1] == "được bảo vệ"
    if WINDOWS:
        names = {s.procs[p].name.lower() for p in prot if p in s.procs}
        assert "csrss.exe" in names and "lsass.exe" in names
    else:
        assert 1 in prot


def test_end_process_checks_start_time_and_kills(tmp_path):
    import subprocess

    import psutil

    from termdeck.web import procs
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        started = psutil.Process(child.pid).create_time()
        # a stale start time means the pid was reused: leave that process alone
        r = procs.end_processes([(child.pid, started - 500)])
        assert child.poll() is None and r["done"] == [child.pid]
        r = procs.end_processes([(child.pid, started)])
        assert r["done"] == [child.pid]
        child.wait(10)
    finally:
        if child.poll() is None:
            child.kill()


def test_grouping_sums_by_program():
    from termdeck.web import procs
    s = procs.Sample(0, 0, 4, 0, 1, 0, 0, 0, 1, "/")
    s.procs = {
        10: procs.Proc(10, 1, "chrome.exe", "", "chrome", procs.ME, 1.0, cpu=10, mem=100),
        11: procs.Proc(11, 10, "chrome.exe", "", "chrome --type=renderer", procs.ME, 2.0, cpu=30, mem=300),
        12: procs.Proc(12, 1, "code", "", "code", procs.ME, 3.0, cpu=1, mem=50),
    }
    g = procs.grouped(s)
    assert [x["name"] for x in g] == ["chrome", "code"]
    assert g[0]["mem"] == 400 and g[0]["cpu"] == 40.0 and len(g[0]["procs"]) == 2
    assert procs.grouped(s, per_core=False)[0]["cpu"] == 10.0


def test_windows_rules_only_touch_their_own_folders(tmp_path, monkeypatch):
    """The Windows rule set, run against a fake profile: caches go, documents stay."""
    from termdeck.cleaner import rules_win
    from termdeck.cleaner.engine import CleanerEngine
    monkeypatch.setattr(rules_win, "running", lambda *names: [])     # no browser open
    from termdeck.cleaner.rules import make_rules
    home = tmp_path / "User"
    local = home / "AppData" / "Local"
    files = {
        local / "Temp" / "a.tmp": 5000,
        local / "Temp" / "sub" / "b.tmp": 7000,
        local / "pip" / "Cache" / "x": 9000,
        local / "Google" / "Chrome" / "User Data" / "Default" / "Cache" / "f_0001": 11000,
        local / "Google" / "Chrome" / "User Data" / "Default" / "Login Data": 100,
        local / "CrashDumps" / "app.dmp": 13000,
        home / "Documents" / "report.docx": 500,
    }
    for f, size in files.items():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * size)
    rules = [r for r in make_rules({}, home, platform="nt")
             if r.id in ("wintemp", "pip", "browser", "wincrash")]
    assert len(rules) == 4
    engine = CleanerEngine(rules, log_path=tmp_path / "log")
    found = engine.scan()
    assert set(found) == {"wintemp", "pip", "browser", "wincrash"}
    items = [i for group in found.values() for i in group]
    engine.clean(items)
    assert not (local / "Temp" / "a.tmp").exists() and not (local / "Temp" / "sub").exists()
    assert (local / "Temp").is_dir()
    assert not (local / "pip" / "Cache" / "x").exists()
    assert not (local / "Google" / "Chrome" / "User Data" / "Default" / "Cache" / "f_0001").exists()
    assert not (local / "CrashDumps" / "app.dmp").exists()
    assert (local / "Google" / "Chrome" / "User Data" / "Default" / "Login Data").exists()
    assert (home / "Documents" / "report.docx").exists()


def test_cleaner_refuses_paths_outside_rule_roots(tmp_path):
    from termdeck.cleaner.engine import CleanerEngine
    from termdeck.cleaner.rules import Item, make_rules
    home = tmp_path / "User"
    (home / "AppData" / "Local" / "pip" / "Cache").mkdir(parents=True)
    victim = home / "Documents"
    victim.mkdir()
    (victim / "f").write_text("x")
    rules = [r for r in make_rules({}, home, platform="nt") if r.id == "pip"]
    engine = CleanerEngine(rules, log_path=tmp_path / "log")
    res = engine.clean([Item("pip", "evil", 1, path=str(victim), contents_only=True)])
    assert res[0].errors and (victim / "f").exists()


def test_disk_scanner_paths_use_the_platform_separator(tmp_path):
    from termdeck.monitor.disk import DiskScanner
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "big.bin").write_bytes(b"x" * 2_000_000)
    res = DiskScanner(str(tmp_path)).run()
    a = res.root.find(os.path.join(str(tmp_path), "a"))
    assert a is not None and a.size >= 2_000_000
    f = res.root.find(os.path.join(str(tmp_path), "a", "b", "big.bin"))
    assert f is not None and not f.is_dir
    assert res.largest[0][1] == os.path.join(str(tmp_path), "a", "b", "big.bin")


def test_ssh_target_resolution_without_ssh_program(tmp_path, monkeypatch):
    from termdeck.web import sshfs
    monkeypatch.setattr(sshfs, "ssh_program", lambda: None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    t = sshfs.resolve(["-p", "2202", "-l", "deploy"], "example.org")
    assert (t.hostname, t.port, t.user) == ("example.org", 2202, "deploy")
    t = sshfs.target_from_cmdline(["ssh", "-p", "2222", "root@10.0.0.5"])
    assert t.key == "root@10.0.0.5:2222" and t.label == "root@10.0.0.5:2222"
    assert sshfs.target_from_cmdline(["ssh", "-V"]) is None


def test_browser_cache_is_locked_while_the_browser_runs(tmp_path, monkeypatch):
    from termdeck.cleaner import rules_win
    home = tmp_path / "User"
    cache = home / "AppData" / "Local" / "Google" / "Chrome" / "User Data" / "Default" / "Cache"
    cache.mkdir(parents=True)
    (cache / "f").write_bytes(b"x" * 5000)
    monkeypatch.setattr(rules_win, "running", lambda *names: ["chrome"])
    items = rules_win.WinBrowserCacheRule({}, home).scan()
    assert items and all(i.disabled_reason and not i.checked for i in items)
