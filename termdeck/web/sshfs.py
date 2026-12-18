"""SFTP for the web edition, straight through paramiko.

The GTK app rides the terminal's own ssh connection (ControlMaster). Windows'
OpenSSH has no ControlMaster, so here the Files panel opens its own
connection to the host the terminal is talking to: same address, same user,
same keys (`ssh -G` tells us what the terminal's ssh resolved), the ssh agent,
the password saved with the host, and as a last resort a password prompt.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

import paramiko
import psutil

from termdeck.ssh.argparse_ssh import parse_ssh_argv
from termdeck.ssh.sftp import SftpError, SftpSession
from termdeck.web.pty_backend import run_hidden, ssh_program

SSH_NAMES = {"ssh", "ssh.exe"}


@dataclass
class Target:
    """Where a terminal's ssh is connected."""
    destination: str                     # what was typed: alias or user@host
    hostname: str
    user: str
    port: int = 22
    identities: list[str] = field(default_factory=list)
    known_hosts: list[str] = field(default_factory=list)
    proxyjump: str = ""
    options: list[str] = field(default_factory=list)
    host_id: str = ""                    # saved host, when the tab was opened from the list

    @property
    def key(self) -> str:
        return f"{self.user}@{self.hostname}:{self.port}"

    @property
    def label(self) -> str:
        port = f":{self.port}" if self.port != 22 else ""
        return f"{self.user}@{self.hostname}{port}"

    def to_json(self) -> dict:
        return {"key": self.key, "label": self.label, "hostname": self.hostname, "user": self.user,
                "port": self.port, "destination": self.destination, "host_id": self.host_id}


def _expand(path: str) -> str:
    return os.path.expanduser(path.strip().strip('"'))


def resolve(options: list[str], destination: str, timeout: float = 5.0) -> Target | None:
    """Ask ssh itself (`ssh -G`) what `destination` means, so ~/.ssh/config applies."""
    user, host, port = "", destination, 22
    if "@" in destination:
        user, host = destination.rsplit("@", 1)
    cfg: dict[str, list[str]] = {}
    ssh = ssh_program()
    if ssh:
        try:
            r = run_hidden([ssh, "-G", *options, destination], timeout=timeout)
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    k, _, v = line.strip().partition(" ")
                    cfg.setdefault(k.lower(), []).append(v)
        except (OSError, ValueError, Exception):
            cfg = {}
    if not cfg:                                             # no ssh program: read the file ourselves
        conf = paramiko.SSHConfig()
        try:
            with open(Path.home() / ".ssh" / "config") as f:
                conf.parse(f)
            look = conf.lookup(host)
            cfg = {k: (v if isinstance(v, list) else [v]) for k, v in look.items()}
        except OSError:
            pass
        for i, o in enumerate(options):
            if o == "-p" and i + 1 < len(options):
                cfg["port"] = [options[i + 1]]
            if o == "-i" and i + 1 < len(options):
                cfg.setdefault("identityfile", []).insert(0, options[i + 1])
            if o == "-l" and i + 1 < len(options):
                cfg["user"] = [options[i + 1]]
    hostname = (cfg.get("hostname") or [host])[0]
    try:
        port = int((cfg.get("port") or [port])[0])
    except ValueError:
        port = 22
    import getpass
    user = user or (cfg.get("user") or [getpass.getuser()])[0]
    ids = [_expand(p) for p in cfg.get("identityfile", [])]
    known = []
    for k in ("userknownhostsfile", "globalknownhostsfile"):
        for v in cfg.get(k, []):
            known += [_expand(x) for x in v.split()]
    jump = (cfg.get("proxyjump") or [""])[0]
    if jump.lower() == "none":
        jump = ""
    if not hostname:
        return None
    return Target(destination, hostname, user, port, [p for p in ids if os.path.isfile(p)],
                  known, jump, list(options))


def ssh_under(pid: int) -> tuple[int, list[str]] | None:
    """The ssh client running in a terminal: `pid` itself or its nearest descendant."""
    try:
        root = psutil.Process(pid)
        cands = [root] + root.children(recursive=True)
    except psutil.Error:
        return None
    for p in cands:
        try:
            if p.name().lower() in SSH_NAMES:
                return p.pid, p.cmdline()
        except psutil.Error:
            continue
    return None


def target_from_cmdline(cmdline: list[str]) -> Target | None:
    cmd = parse_ssh_argv(cmdline[1:])
    if cmd.non_login or not cmd.destination:
        return None
    return resolve(cmd.options, cmd.destination)


class ParamikoSession(SftpSession):
    """Same operations as SftpSession, over a paramiko connection we own."""

    def __init__(self, client: paramiko.SSHClient, extra: list[paramiko.SSHClient] | None = None):
        super().__init__([])
        self.client = client
        self.extra = extra or []                # jump hosts to close with us
        self.sftp = client.open_sftp()
        try:
            self.home = self.sftp.normalize(".")
        except OSError:
            self.home = "/"

    def open(self, timeout: float = 20) -> "ParamikoSession":
        return self

    @property
    def alive(self) -> bool:
        t = self.client.get_transport() if self.client else None
        return self.sftp is not None and t is not None and t.is_active()

    def close(self) -> None:
        for c in [self.sftp, self.client, *self.extra]:
            try:
                if c:
                    c.close()
            except Exception:
                pass
        self.sftp = None


class NeedPassword(Exception):
    pass


class Connector:
    """Opens SFTP sessions. `ask(prompt) -> str | None` is called (from a worker
    thread) when keys and saved passwords are not enough; `secret_for(target)`
    returns a saved password/passphrase or None."""

    def __init__(self, ask=None, secret_for=None):
        self.ask = ask
        self.secret_for = secret_for or (lambda t: None)
        self.targets: dict[str, Target] = {}
        self._passwords: dict[str, str] = {}             # this run only, never written
        self._lock = threading.Lock()

    def remember(self, t: Target) -> None:
        with self._lock:
            self.targets[t.key] = t

    def _client(self, t: Target, sock=None) -> paramiko.SSHClient:
        c = paramiko.SSHClient()
        try:
            c.load_system_host_keys()
        except OSError:
            pass
        for f in t.known_hosts:
            try:
                c.load_host_keys(f)
            except (OSError, paramiko.SSHException):
                pass
        c.set_missing_host_key_policy(paramiko.RejectPolicy())
        password = self._passwords.get(t.key) or self.secret_for(t)
        tries = 0
        while True:
            try:
                c.connect(t.hostname, port=t.port, username=t.user,
                          key_filename=t.identities or None, password=password,
                          passphrase=password, allow_agent=True, look_for_keys=True,
                          timeout=15, auth_timeout=20, banner_timeout=20, sock=sock)
                if password:
                    self._passwords[t.key] = password
                return c
            except paramiko.BadHostKeyException as e:
                raise SftpError(f"Khoá máy chủ của {t.hostname} đã thay đổi so với known_hosts. "
                                "Không kết nối để tránh bị giả mạo.") from e
            except (paramiko.AuthenticationException, paramiko.PasswordRequiredException) as e:
                tries += 1
                self._passwords.pop(t.key, None)
                if self.ask is None or tries > 3:
                    raise SftpError(f"Không đăng nhập được vào {t.label}.") from e
                password = self.ask(f"Mật khẩu (hoặc passphrase của khoá) cho {t.label}")
                if not password:
                    raise SftpError("Đã huỷ nhập mật khẩu.") from e
                # a fresh socket is needed after a failed auth through a jump host
                if sock is not None:
                    raise NeedPassword(password) from e
            except paramiko.SSHException as e:
                if "not found in known_hosts" in str(e):
                    raise SftpError(
                        f"Chưa có khoá máy chủ của {t.hostname} trong known_hosts. Hãy ssh tới máy "
                        "này một lần trong terminal và trả lời 'yes' trước.") from e
                raise SftpError(str(e) or "Lỗi SSH.") from e
            except OSError as e:
                raise SftpError(f"Không kết nối được tới {t.hostname}:{t.port}: "
                                f"{e.strerror or e}") from e

    def open(self, key: str) -> ParamikoSession:
        t = self.targets.get(key)
        if t is None:
            raise SftpError("Không còn thông tin kết nối của máy này.")
        extra: list[paramiko.SSHClient] = []
        sock = None
        if t.proxyjump:
            first = t.proxyjump.split(",")[0]
            j = resolve([], first)
            if j is None:
                raise SftpError(f"Không hiểu máy trung gian {first}.")
            jc = self._client(j)
            extra.append(jc)

            def channel():
                return jc.get_transport().open_channel(
                    "direct-tcpip", (t.hostname, t.port), ("127.0.0.1", 0))
            sock = channel()
            for _ in range(4):
                try:
                    return ParamikoSession(self._client(t, sock), extra)
                except NeedPassword as e:
                    self._passwords[t.key] = str(e)
                    sock = channel()
            raise SftpError(f"Không đăng nhập được vào {t.label}.")
        return ParamikoSession(self._client(t), extra)
