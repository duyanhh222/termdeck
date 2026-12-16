import os
import pty
import select
import subprocess
import time

from termdeck.ssh.argparse_ssh import parse_ssh_argv
from termdeck.terminal.ssh_watcher import SshWatcher, target_from_pid


def test_parse_argv():
    c = parse_ssh_argv(["-p", "2222", "-o", "A=b", "-t", "-L", "80:x:80", "user@h", "ls", "-l"])
    assert c.destination == "user@h" and c.command == ["ls", "-l"]
    assert c.options == ["-p", "2222", "-o", "A=b"]
    assert not c.non_login
    assert parse_ssh_argv(["-G", "h"]).non_login
    assert parse_ssh_argv(["-O", "check", "h"]).non_login
    assert parse_ssh_argv(["-V"]).non_login
    assert parse_ssh_argv(["-p2222", "-luser", "h"]).options == ["-p", "2222", "-l", "user"]


def test_watcher_finds_ssh_in_pty(sshd, tmp_path):
    """Like a tab: a shell in a PTY runs ssh via the wrapper options; the watcher
    must find the target and see the control socket become ready."""
    import tempfile
    from pathlib import Path
    cm = Path(tempfile.mkdtemp(prefix="cm", dir="/tmp"))   # unix socket paths max 108 bytes
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("bash", ["bash", "--norc", "-i"])
    try:
        time.sleep(0.3)
        cmd = (f"ssh -o ControlMaster=auto -o ControlPath={cm}/cm-%C -o ControlPersist=5 "
               f"{' '.join(sshd.ssh_base())} sleep 20\n")
        os.write(fd, cmd.encode())
        w = SshWatcher()
        target = None
        for _ in range(60):
            time.sleep(0.2)
            target = w.poll(fd, pid)
            if target and target.ready:
                break
        assert target is not None and target.ready
        assert target.hostname == "127.0.0.1" and target.port == sshd.port
        assert target.socket.startswith(str(cm))
        assert target.alias == "testhost"
    finally:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
        # the master renames itself ("ssh: <socket> [mux]"), so ask it to exit
        for sock in cm.glob("cm-*"):
            subprocess.run(["ssh", "-S", str(sock), "-O", "exit", "x"], capture_output=True)


def test_target_from_non_ssh():
    assert target_from_pid(os.getpid()) is None


def test_watcher_finds_autorun_ssh(sshd, tmp_path):
    """One-click connect: the hook evals ssh while bash starts, before job
    control, so ssh shares the shell's process group. Still detected."""
    import tempfile
    from pathlib import Path

    from termdeck.terminal import shell_hook
    cm = Path(tempfile.mkdtemp(prefix="cm", dir="/tmp"))
    home = tmp_path / "home"
    home.mkdir()
    autorun = f"ssh {' '.join(sshd.ssh_base())} sleep 20"
    argv, envv, hooked = shell_hook.build("/bin/bash", True, {"TERMDECK_AUTORUN": autorun,
                                                            "HOME": str(home)})
    env = dict(e.split("=", 1) for e in envv)
    env["TERMDECK_CM_DIR"] = str(cm)
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(argv[0], argv, env)
    try:
        w = SshWatcher()
        target = None
        for _ in range(75):
            time.sleep(0.2)
            try:
                os.read(fd, 65536) if select.select([fd], [], [], 0)[0] else None
            except OSError:
                pass
            target = w.poll(fd, pid)
            if target and target.ready:
                break
        assert target is not None and target.ready
        assert target.socket.startswith(str(cm))
    finally:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
        # the master renames itself ("ssh: <socket> [mux]"), so ask it to exit
        for sock in cm.glob("cm-*"):
            subprocess.run(["ssh", "-S", str(sock), "-O", "exit", "x"], capture_output=True)
