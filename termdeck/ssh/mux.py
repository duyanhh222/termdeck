"""SshMux: OpenSSH control sockets (check, exit, open a background master)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess

from termdeck import paths


def check(socket_path: str) -> bool:
    if not socket_path or not os.path.exists(socket_path):
        return False
    r = subprocess.run(["ssh", "-S", socket_path, "-O", "check", "x"], capture_output=True,
                       timeout=5)
    return r.returncode == 0


def exit_master(socket_path: str) -> bool:
    if not socket_path:
        return False
    r = subprocess.run(["ssh", "-S", socket_path, "-O", "exit", "x"], capture_output=True,
                       timeout=5)
    return r.returncode == 0


def own_socket_path(argv: list[str]) -> str:
    """Socket for masters the app opens itself (not from a tab)."""
    digest = hashlib.sha1("\0".join(argv).encode()).hexdigest()[:20]
    return str(paths.runtime_dir() / f"app-{digest}")


def open_master(argv: list[str], persist_minutes: int = 10, ticket: str | None = None,
                timeout: float = 60) -> tuple[str | None, str]:
    """Open a background master for `ssh <argv>`. Returns (socket, error).

    Prompts go to termdeck-askpass: the saved secret first (ticket), then a
    graphical prompt (zenity) since there is no terminal.
    """
    sock = own_socket_path(argv)
    if check(sock):
        return sock, ""
    env = dict(os.environ)
    env["SSH_ASKPASS"] = str(paths.data_file("termdeck-askpass"))
    env["SSH_ASKPASS_REQUIRE"] = "force"
    env["TERMDECK_ASKPASS_GUI"] = "1" if shutil.which("zenity") else "0"
    if ticket:
        env["TERMDECK_ASKPASS_TICKET"] = ticket
    cmd = ["ssh", "-o", "ControlMaster=yes", "-o", f"ControlPath={sock}",
           "-o", f"ControlPersist={int(persist_minutes)}m", "-o", "StrictHostKeyChecking=yes",
           "-N", "-f", *argv]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env,
                           stdin=subprocess.DEVNULL, start_new_session=True)
    except subprocess.TimeoutExpired:
        return None, "Hết thời gian chờ kết nối."
    if r.returncode != 0 or not check(sock):
        err = (r.stderr or "").strip().splitlines()
        return None, err[-1] if err else "Không kết nối được."
    return sock, ""
