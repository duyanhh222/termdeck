"""Killing other users' processes: escalate through pkexec, never silently fail."""
import os
import signal
import subprocess
import time
from types import SimpleNamespace

import psutil
import pytest

pytest.importorskip("gi")
from gi.repository import GLib  # noqa: E402

from termdeck.ui import dialogs  # noqa: E402


class Win:
    def __init__(self):
        self.toasts = []

    def toast(self, text):
        self.toasts.append(text)


def spin(cond, timeout=3.0):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        ctx.iteration(False)
        time.sleep(0.01)
    return cond()


def root_proc():
    p = psutil.Process(1)
    return SimpleNamespace(pid=1, create_time=p.create_time())


@pytest.fixture
def fake_pkexec(monkeypatch):
    calls = []
    state = {"rc": 0}

    def run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=state["rc"], stdout="", stderr="")
    monkeypatch.setattr(subprocess, "run", run)
    return calls, state


@pytest.mark.skipif(os.getuid() == 0, reason="needs a non-root user")
def test_signal_reports_processes_needing_admin():
    child = subprocess.Popen(["sleep", "30"])
    mine = SimpleNamespace(pid=child.pid, create_time=psutil.Process(child.pid).create_time())
    need_admin, failed = dialogs._signal([mine, root_proc()], signal.SIGTERM)
    child.wait(timeout=3)
    assert [p.pid for p in need_admin] == [1] and failed == []


@pytest.mark.skipif(os.getuid() == 0, reason="needs a non-root user")
def test_send_signal_escalates_with_pkexec(fake_pkexec):
    calls, _ = fake_pkexec
    done = []
    win = Win()
    dialogs.send_signal(win, [root_proc()], signal.SIGKILL, "x", lambda: done.append(1))
    assert spin(lambda: done)
    assert calls == [["pkexec", "/usr/bin/kill", "-SIGKILL", "--", "1"]]
    assert win.toasts == []


@pytest.mark.skipif(os.getuid() == 0, reason="needs a non-root user")
def test_cancelled_password_prompt(fake_pkexec):
    calls, state = fake_pkexec
    state["rc"] = 126
    done = []
    win = Win()
    dialogs.send_signal(win, [root_proc()], signal.SIGKILL, "x", lambda: done.append(1))
    assert spin(lambda: win.toasts)
    assert not done and "đã huỷ" in win.toasts[0]


def test_reused_pid_is_not_signalled(fake_pkexec):
    calls, _ = fake_pkexec
    res = []
    stale = SimpleNamespace(pid=1, create_time=psutil.Process(1).create_time() + 1000)
    dialogs.admin_signal(Win(), [stale], signal.SIGTERM, res.append)
    assert res == [True] and calls == []
