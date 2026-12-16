from termdeck.monitor.describe import Describer, program_title
from termdeck.monitor.grouping import group_processes
from termdeck.monitor.sampler import ME, ProcInfo


def P(pid, ppid, name, cmd=None, exe=None, tty=None, rss=100):
    return ProcInfo(pid=pid, ppid=ppid, name=name, exe=exe or f"/usr/bin/{name}",
                    cmdline=cmd if cmd is not None else [name], uid=ME, user="me", status="sleeping",
                    create_time=float(pid), rss=rss, terminal=tty)


def title(name, cmd, exe=None):
    return program_title(P(1, 0, name, cmd, exe))


def test_program_titles():
    assert title("python", ["/x/.cache/uv/a/bin/python", "/x/.cache/uv/a/bin/mcp-proxy-for-aws", "h"]) \
        == ("mcp-proxy-for-aws", "python")
    assert title("python", ["/venv/bin/python", "-m", "localstack.runtime.main"]) == ("localstack", "python")
    assert title("python3", ["python3", "-m", "termdeck"]) == ("termdeck", "python3")
    assert title("python3", ["python3", "-X", "dev", "manage.py", "runserver"])[0] == "manage.py"
    assert title("python3", ["python3", "-c", "print(1)"]) == ("python3 -c", None)
    assert title("node", ["/n/bin/node", "/h/.cursor/playwright-mcp/node_modules/@playwright/mcp/cli.js"]) \
        == ("@playwright/mcp", "node")
    assert title("node", ["node", "/h/.npm/_npx/1/node_modules/.bin/backlog-mcp-server"])[0] == "backlog-mcp-server"
    assert title("node", ["node", "/srv/shop/server/index.js"])[0] == "server/index.js"
    assert title("node", ["npm exec backlog-mcp-server", "", ""], exe="/n/bin/node") \
        == ("npm exec backlog-mcp-server", None)
    assert title("node", ["node", "/p/node_modules/.bin/../jest/bin/jest.js", "--coverage"])[0] == "jest"
    assert title("java", ["java", "-Xmx1g", "-jar", "/opt/app/sonar.jar"])[0] == "sonar.jar"
    assert title("mysqld", ["mysqld", "--user=mysql"]) == ("mysqld", None)
    assert title("python", []) == ("python", None)


def make(procs, cgroups, cwds=None, docker=None):
    d = Describer(cgroup_reader=lambda pid: cgroups.get(pid, ""),
                  cwd_reader=lambda pid: (cwds or {}).get(pid, ""),
                  docker_lookup=lambda: docker or {}, apps={})
    d.begin(procs)
    return d


def test_jobs_docker_and_subtitles():
    term = "/user.slice/user-1000.slice/user@1000.service/app.slice/app-org.gnome.Terminal.slice/vte-spawn-1.scope"
    cid = "ab" * 32
    procs = {p.pid: p for p in [
        P(100, 1, "gnome-terminal-", exe="/usr/libexec/gnome-terminal-server"),
        P(200, 100, "bash", tty="/dev/pts/1"),
        P(201, 200, "claude", ["claude", "--resume"], rss=500),
        P(202, 201, "uv", ["uv", "tool", "run", "mcp-proxy-for-aws"]),
        P(203, 202, "python", ["/c/bin/python", "/c/bin/mcp-proxy-for-aws"], rss=300),
        P(204, 201, "npm exec backlo", ["npm exec backlog-mcp-server"], exe="/n/node"),
        P(205, 204, "sh", ["sh", "-c", "backlog-mcp-server"], tty="/dev/pts/1"),
        P(206, 205, "node", ["node", "/x/node_modules/.bin/backlog-mcp-server"]),
        P(300, 100, "bash", tty="/dev/pts/2"),
        P(301, 300, "claude", ["claude"]),
        P(900, 1, "containerd-shim", ["/usr/bin/containerd-shim-runc-v2", "-namespace", "moby", "-id", cid]),
        P(901, 900, "mysqld", ["mysqld"]),
    ]}
    cg = {pid: term for pid in (200, 201, 202, 203, 204, 205, 206, 300, 301)}
    cg[900] = "/system.slice/containerd.service"
    cg[901] = f"/system.slice/docker-{cid}.scope"
    cwds = {201: "/home/u/proj/unity", 301: "/home/u/proj/web", 203: "/home/u/proj/unity"}
    d = make(procs, cg, cwds, docker={cid: "dime-mysql"})
    d.app_name = lambda app_id: "Terminal"

    glist = group_processes(procs, describer=d, apps={})
    groups = {g.key.split(":")[0] + ":" + g.name: g for g in glist}
    job = next(g for g in glist if g.root and g.root.pid == 201)
    # everything the claude session spawned, including the sh -c of npm, belongs to it
    assert sorted(job.pids) == [201, 202, 203, 204, 205, 206]
    assert job.name == "claude" and job.subtitle == "unity · Terminal"
    other = next(g for g in glist if g.root and g.root.pid == 301)
    assert other.pids == [301] and other.subtitle == "web · Terminal"

    dock = groups["docker:dime-mysql"]
    assert sorted(dock.pids) == [900, 901]
    assert d.host(procs[901]).name == "Docker: dime-mysql"

    # inside the job group, rows say what they are and who started them
    assert d.subtitle(procs[203], job.root, None) == "python"     # "từ claude" is the header
    assert d.subtitle(procs[206], job.root, None) == "node"
    assert d.subtitle(procs[201], job.root, None) == ""
    # outside any group, the row carries the full origin
    assert d.subtitle(procs[203]) == "python · từ claude · unity · Terminal"
    # the shells themselves are not jobs
    assert d.job_root(procs[200]) is None
