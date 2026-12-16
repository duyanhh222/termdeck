"""The Files panel must follow the directory of *its own* tab, even when two
tabs share one SSH connection to the same server."""
import os
import pty
import select
import subprocess
import time

from termdeck.ui.files_panel import remote_cwd_script


def open_shell(sock, sshd, pane_id, directory):
    pid, fd = pty.fork()
    if pid == 0:
        args = ["ssh", "-S", sock, "-tt"]
        if pane_id:
            os.environ["LC_TERMDECK_PANE"] = pane_id
            args += ["-o", "SendEnv=LC_TERMDECK_PANE"]
        os.execvp("ssh", args + [*sshd.ssh_base(), f"cd {directory} && exec bash --norc -i"])
    return pid, fd


def drain(fds, seconds):
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select(fds, [], [], 0.1)
        for fd in r:
            try:
                os.read(fd, 4096)
            except OSError:
                pass


def ask(sock, sshd, pane_id):
    r = subprocess.run(["ssh", "-S", sock, "-o", "BatchMode=yes", *sshd.ssh_base(),
                        remote_cwd_script(pane_id)], capture_output=True, text=True, timeout=10)
    return r.stdout.strip()


def test_each_tab_gets_its_own_directory(sshd, master, tmp_path):
    sock, _ = master
    a, b = tmp_path / "proj-a", tmp_path / "proj-b"
    a.mkdir()
    b.mkdir()
    s1 = open_shell(sock, sshd, "aaaa11112222", a)
    s2 = open_shell(sock, sshd, "bbbb33334444", b)
    try:
        drain([s1[1], s2[1]], 2.0)
        assert ask(sock, sshd, "aaaa11112222") == str(a)
        assert ask(sock, sshd, "bbbb33334444") == str(b)
        # unknown pane with two untagged-matching shells: refuse to guess
        assert ask(sock, sshd, "cccc55556666") == ""
    finally:
        for pid, fd in (s1, s2):
            os.kill(pid, 9)
            os.waitpid(pid, 0)
            os.close(fd)


def test_untagged_single_shell_falls_back(sshd, master, tmp_path):
    sock, _ = master
    d = tmp_path / "only"
    d.mkdir()
    s = open_shell(sock, sshd, None, d)
    try:
        drain([s[1]], 2.0)
        assert ask(sock, sshd, "dddd77778888") == str(d)
    finally:
        os.kill(s[0], 9)
        os.waitpid(s[0], 0)
        os.close(s[1])
