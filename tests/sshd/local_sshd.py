"""Run a throw-away OpenSSH server as the current user, for integration tests.

The server listens on 127.0.0.1 on a free port, accepts only a temporary key
(optionally passphrase-protected) and serves SFTP. Nothing outside the temp
directory is touched; the caller's ~/.ssh/config is bypassed with `-F`.
"""

from __future__ import annotations

import os
import socket
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

SSHD = "/usr/sbin/sshd"
SFTP_SERVER = "/usr/lib/openssh/sftp-server"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class LocalSshd:
    root: Path
    port: int
    key: Path
    client_config: Path
    proc: subprocess.Popen

    @property
    def user(self) -> str:
        return os.environ.get("USER") or os.getlogin()

    def ssh_base(self) -> list[str]:
        """Arguments that reach this server from a plain `ssh`."""
        return ["-F", str(self.client_config), "testhost"]

    def stop(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def start(passphrase: str | None = None, root: Path | None = None) -> LocalSshd:
    root = Path(root or tempfile.mkdtemp(prefix="termdeck-sshd-"))
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    host_key = root / "host_ed25519"
    key = root / "client_ed25519"
    for path, pw in ((host_key, ""), (key, passphrase or "")):
        if not path.exists():
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", pw, "-f", str(path)],
                           check=True)
    auth = root / "authorized_keys"
    auth.write_text(key.with_suffix(".pub").read_text())
    os.chmod(auth, 0o600)

    port = _free_port()
    cfg = root / "sshd_config"
    cfg.write_text(f"""\
Port {port}
ListenAddress 127.0.0.1
HostKey {host_key}
PidFile {root}/sshd.pid
AuthorizedKeysFile {auth}
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
StrictModes no
MaxSessions 10
AcceptEnv LANG LC_*
Subsystem sftp {SFTP_SERVER}
""")
    known = root / "known_hosts"
    pub = host_key.with_suffix(".pub").read_text().split()
    known.write_text(f"[127.0.0.1]:{port} {pub[0]} {pub[1]}\n")
    client_cfg = root / "ssh_config"
    client_cfg.write_text(f"""\
Host testhost
    HostName 127.0.0.1
    Port {port}
    User {os.environ.get('USER')}
    IdentityFile {key}
    IdentitiesOnly yes
    UserKnownHostsFile {known}
    StrictHostKeyChecking yes
    PasswordAuthentication no
""")
    proc = subprocess.Popen([SSHD, "-D", "-e", "-f", str(cfg)],
                            stdout=subprocess.DEVNULL, stderr=open(root / "sshd.log", "w"))
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    else:
        proc.kill()
        raise RuntimeError("sshd did not start: " + (root / "sshd.log").read_text())
    return LocalSshd(root, port, key, client_cfg, proc)
