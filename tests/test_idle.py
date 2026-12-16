import os
import subprocess
import sys
import time

import psutil
import pytest

from termdeck.cleaner.idle import (DUPLICATE, ORPHAN, SLEEPING, ZOMBIE, IdleDetector, SampleStore)
from termdeck.monitor.sampler import ME, ProcInfo


def P(pid, ppid=1000, name="node", cmd=None, exe="/usr/bin/node", status="sleeping", ct=None,
      rss=10 << 20, terminal="/dev/pts/1", cpu_total=1.0, ports=None):
    return ProcInfo(pid=pid, ppid=ppid, name=name, exe=exe, cmdline=cmd or [name, "server.js"],
                    uid=ME, user="me", status=status, create_time=ct or time.time() - 100,
                    rss=rss, terminal=terminal, cpu_total=cpu_total, ports=ports or [])


@pytest.fixture
def det(tmp_path):
    return IdleDetector(idle_hours=6, idle_ram_mb=150, store=SampleStore(tmp_path / "s.json"))


def kinds(sugs):
    return {(s.kind, s.proc.pid) for s in sugs}


def test_zombie_orphan_duplicate(det, monkeypatch):
    import termdeck.cleaner.idle as idle
    monkeypatch.setattr(idle, "_cwd", lambda pid: "/proj")
    monkeypatch.setattr(idle, "_cgroup", lambda pid: "0::/user.slice/user-1000.slice/user@1000.service/app.slice/x.scope")
    monkeypatch.setattr(idle, "has_gui", lambda p: False)
    procs = {p.pid: p for p in [
        P(1000, ppid=1, name="bash", exe="/usr/bin/bash", cmd=["bash"]),
        P(2001, status="zombie", ppid=1000, name="defunct"),
        P(2002, ppid=1, terminal=None, ports=[5173], cmd=["node", "vite", "--port", "5173"]),
        P(2003, ppid=1000, cmd=["node", "app.js", "--port", "3000"], ct=time.time() - 500),
        P(2004, ppid=1000, cmd=["node", "app.js", "--port", "3001"], ct=time.time() - 50),
        P(2005, ppid=1, terminal=None, name="someapp", exe="/opt/someapp", cmd=["/opt/someapp"]),
    ]}
    s = det.detect(procs, protected_pids=set(), tab_pids=set())
    k = kinds(s)
    assert (ZOMBIE, 2001) in k
    assert (ORPHAN, 2002) in k
    assert (DUPLICATE, 2003) in k and (DUPLICATE, 2004) not in k   # newest kept
    assert not any(pid == 2005 for _, pid in k)                     # not a dev tool, no port


def test_never_suggest_tabs_protected_other_users(det, monkeypatch):
    import termdeck.cleaner.idle as idle
    monkeypatch.setattr(idle, "_cwd", lambda pid: "/p")
    monkeypatch.setattr(idle, "_cgroup", lambda pid: "")
    tab_shell = P(3000, ppid=1, name="bash", exe="/usr/bin/bash", cmd=["bash"])
    child = P(3001, ppid=3000, status="zombie")
    other = P(3002, ppid=1, terminal=None, ports=[80])
    other.uid = ME + 1
    gs = P(3003, ppid=1, name="gnome-shell", terminal=None, ports=[1])
    procs = {p.pid: p for p in [tab_shell, child, other, gs]}
    assert det.detect(procs, protected_pids=set(), tab_pids={3000}) == []


def test_long_sleeping_estimated_from_lifetime(det, monkeypatch):
    import termdeck.cleaner.idle as idle
    monkeypatch.setattr(idle, "_cwd", lambda pid: "/p")
    monkeypatch.setattr(idle, "_cgroup", lambda pid: "")
    monkeypatch.setattr(idle, "_has_network", lambda pid: False)
    monkeypatch.setattr(idle, "has_gui", lambda p: False)
    old = P(4000, ppid=999, name="java", exe="/usr/bin/java", ct=time.time() - 10 * 3600,
            rss=400 << 20, cpu_total=2.0)
    small = P(4001, ppid=999, name="java", exe="/usr/bin/javax", ct=time.time() - 10 * 3600,
              rss=10 << 20, cpu_total=2.0)
    s = det.detect({p.pid: p for p in [old, small]}, set(), set())
    assert [(x.kind, x.proc.pid, x.estimated) for x in s] == [(SLEEPING, 4000, True)]


def test_real_zombie_detected_with_sampler(tmp_path):
    """A real zombie child of this test process shows up through the sampler."""
    from termdeck.events import EventBus
    from termdeck.monitor.sampler import ProcessSampler
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    time.sleep(0.5)                      # exits, not reaped -> zombie
    try:
        snap = ProcessSampler(EventBus()).sample()
        assert snap.procs[p.pid].status == psutil.STATUS_ZOMBIE
        det = IdleDetector(store=SampleStore(tmp_path / "s.json"))
        sugs = det.detect(snap.procs, protected_pids=set(), tab_pids=set())
        assert any(s.kind == ZOMBIE and s.proc.pid == p.pid for s in sugs)
    finally:
        p.wait()
