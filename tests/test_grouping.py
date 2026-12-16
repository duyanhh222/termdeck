from termdeck.monitor.grouping import DesktopApp, group_processes
from termdeck.monitor.sampler import ProcInfo, ME


def P(pid, ppid, name, exe="", rss=100, cpu=0.0):
    return ProcInfo(pid=pid, ppid=ppid, name=name, exe=exe or f"/usr/bin/{name}", cmdline=[name],
                    uid=ME, user="me", status="running", create_time=pid, rss=rss, cpu=cpu)


def test_cgroup_then_desktop_then_exe():
    procs = {p.pid: p for p in [
        P(10, 1, "code", rss=500), P(11, 10, "code", rss=300),          # cgroup scope
        P(20, 1, "firefox", rss=700), P(21, 20, "Web Content", exe="/usr/lib/firefox/firefox"),
        P(30, 1, "bash"), P(31, 30, "node", rss=50), P(32, 30, "node", rss=60),
        P(40, 1, "lonely"),
    ]}
    cg = {10: "code", 11: "code"}
    apps = {"firefox": DesktopApp("Firefox", "firefox", "firefox"),
            "code": DesktopApp("Visual Studio Code", "vscode", "code")}
    groups = {g.name: g for g in group_processes(procs, cgroup_lookup=cg.get, apps=apps)}
    assert sorted(groups["Visual Studio Code"].pids) == [10, 11]
    assert sorted(groups["Firefox"].pids) == [20, 21]
    # node started from a shell is not swallowed by any app; both share exe+parent
    assert sorted(groups["node"].pids) == [31, 32]
    assert groups["node"].mem == 110
    assert groups["lonely"].pids == [40]
