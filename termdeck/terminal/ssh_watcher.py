"""Find out whether a tab is running `ssh`, where to, and whether its control
socket is ready for the Files panel. No GTK here.
"""

from __future__ import annotations

import dataclasses
import os
import subprocess
import time
from dataclasses import dataclass, field

from termdeck.ssh.argparse_ssh import SshCommand, parse_ssh_argv


@dataclass
class SshTarget:
    pid: int
    destination: str
    options: list[str]
    user: str = ""
    hostname: str = ""
    port: int = 22
    alias: str = ""
    proxyjump: str = ""
    identity: str = ""
    socket: str = ""
    ready: bool = False
    since: float = field(default_factory=time.time)

    @property
    def key(self) -> str:
        """Identifies the remote endpoint (same as a saved host's key)."""
        return endpoint_key(self.user, self.hostname, self.port)

    @property
    def label(self) -> str:
        return self.alias or self.hostname

    def ssh_args(self) -> list[str]:
        """Arguments for a side process that rides this tab's connection."""
        if self.socket:
            return ["-S", self.socket, "-o", "BatchMode=yes", self.destination]
        return [*self.options, self.destination]


def endpoint_key(user: str, hostname: str, port: int | str) -> str:
    return f"{user}@{hostname}:{port}"


def read_cmdline(pid: int) -> list[str]:
    try:
        raw = open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return []
    return [a.decode(errors="replace") for a in raw.split(b"\0")[:-1]]


def foreground_pid(pty_fd: int) -> int | None:
    try:
        return os.tcgetpgrp(pty_fd)
    except OSError:
        return None


def resolve(cmd: SshCommand, timeout: float = 3.0) -> dict[str, str]:
    """`ssh -G`: the effective configuration OpenSSH would use."""
    try:
        out = subprocess.run(["ssh", "-G", *cmd.options, cmd.destination], capture_output=True,
                             text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    conf: dict[str, str] = {}
    for line in out.splitlines():
        k, _, v = line.partition(" ")
        if k == "identityfile":
            conf.setdefault(k, v)
        else:
            conf[k] = v
    return conf


def check_socket(socket_path: str, destination: str = "x", timeout: float = 3.0) -> bool:
    if not socket_path or not os.path.exists(socket_path):
        return False
    try:
        r = subprocess.run(["ssh", "-S", socket_path, "-O", "check", destination],
                           capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def target_from_pid(pid: int) -> SshTarget | None:
    argv = read_cmdline(pid)
    if not argv or os.path.basename(argv[0]) != "ssh":
        return None
    cmd = parse_ssh_argv(argv[1:])
    if cmd.non_login or not cmd.destination:
        return None
    conf = resolve(cmd)
    if not conf:
        return None
    host = cmd.destination.rsplit("@", 1)[-1]
    if host.startswith("ssh://"):
        host = host[6:]
    cp = conf.get("controlpath", "none")
    return SshTarget(
        pid=pid, destination=cmd.destination, options=cmd.options,
        user=conf.get("user", ""), hostname=conf.get("hostname", host),
        port=int(conf.get("port", "22") or 22), alias=host,
        proxyjump="" if conf.get("proxyjump", "none") == "none" else conf.get("proxyjump", ""),
        identity=conf.get("identityfile", ""),
        socket="" if cp == "none" else os.path.expanduser(cp))


def ssh_child(shell_pid: int) -> int | None:
    """The single `ssh` process directly under the shell, if any."""
    kids: list[int] = []
    try:
        for t in os.listdir(f"/proc/{shell_pid}/task"):
            with open(f"/proc/{shell_pid}/task/{t}/children") as f:
                kids += [int(x) for x in f.read().split()]
    except (OSError, ValueError):
        return None
    hits = [k for k in kids if os.path.basename((read_cmdline(k) or [""])[0]) == "ssh"]
    return hits[0] if len(hits) == 1 else None


class SshWatcher:
    """Polled once per second per tab by the UI (the calls are cheap)."""

    RECHECK = 10.0

    def __init__(self):
        self._cache: dict[int, SshTarget] = {}
        self._checked: dict[int, float] = {}

    def poll(self, pty_fd: int, shell_pid: int) -> SshTarget | None:
        pg = foreground_pid(pty_fd)
        if pg and pg == shell_pid:
            # A command run while the shell starts up (one-click connect evals it
            # from the rc file, before job control is on) stays in the shell's
            # process group, so look for an ssh child of the shell instead.
            pg = ssh_child(shell_pid)
        if not pg:
            return None
        target = self._cache.get(pg)
        if target is None:
            if not os.path.exists(f"/proc/{pg}"):
                return None
            target = target_from_pid(pg)
            if target is None:
                return None
            self._cache = {pg: target}
            self._checked.clear()
        if not os.path.exists(f"/proc/{pg}"):
            self._cache.pop(pg, None)
            return None
        now = time.time()
        if not target.ready or now - self._checked.get(pg, 0) > self.RECHECK:
            target.ready = check_socket(target.socket, target.destination)
            self._checked[pg] = now
        # a copy, so the UI can compare the previous and the new state
        return dataclasses.replace(target)
