"""SftpClient over a side `ssh -s sftp` process riding an existing connection.

The ssh process talks SFTP on its stdin/stdout; we hand paramiko one end of
a socketpair whose other end is the process's stdio (PLAN 10.2, spike 2).
"""

from __future__ import annotations

import posixpath
import select
import socket
import stat
import subprocess
import threading
from dataclasses import dataclass

import paramiko


class _StdioSock(socket.socket):
    """A real socket (paramiko's select loop needs one) with the Channel bits it calls."""

    def get_name(self) -> str:
        return "ssh-stdio"

    def recv_ready(self) -> bool:
        return bool(select.select([self], [], [], 0)[0])


@dataclass
class RemoteEntry:
    name: str
    path: str
    is_dir: bool
    is_link: bool
    size: int
    mtime: float
    mode: int
    uid: int
    gid: int

    @property
    def perms(self) -> str:
        return stat.filemode(self.mode)


class SftpError(Exception):
    pass


class SftpSession:
    def __init__(self, ssh_args: list[str]):
        self.ssh_args = ssh_args
        self.proc: subprocess.Popen | None = None
        self.sftp: paramiko.SFTPClient | None = None
        self.lock = threading.RLock()
        self.home = "/"

    def open(self, timeout: float = 20) -> "SftpSession":
        a, b = socket.socketpair()
        try:
            self.proc = subprocess.Popen(["ssh", *self.ssh_args[:-1], "-s", self.ssh_args[-1], "sftp"],
                                         stdin=b, stdout=b, stderr=subprocess.PIPE,
                                         close_fds=True, start_new_session=True)
        finally:
            b.close()
        sock = _StdioSock(fileno=a.detach())
        sock.settimeout(None)
        result: dict = {}

        def init():
            try:
                result["c"] = paramiko.SFTPClient(sock)
            except Exception as e:
                result["e"] = e
        t = threading.Thread(target=init, daemon=True)
        t.start()
        t.join(timeout)
        if "c" not in result:
            err = ""
            if self.proc.poll() is not None and self.proc.stderr:
                err = self.proc.stderr.read().decode(errors="replace").strip()
            self.close()
            raise SftpError(err or str(result.get("e") or "Không mở được kênh SFTP."))
        self.sftp = result["c"]
        try:
            self.home = self.sftp.normalize(".")
        except OSError:
            self.home = "/"
        return self

    @property
    def alive(self) -> bool:
        return self.sftp is not None and self.proc is not None and self.proc.poll() is None

    def close(self) -> None:
        try:
            if self.sftp:
                self.sftp.close()
        except Exception:
            pass
        self.sftp = None
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    # ------------------------------------------------------------ operations
    def listdir(self, path: str) -> list[RemoteEntry]:
        with self.lock:
            attrs = self.sftp.listdir_attr(path)
        out = []
        for a in attrs:
            full = posixpath.join(path, a.filename)
            mode = a.st_mode or 0
            is_link = stat.S_ISLNK(mode)
            is_dir = stat.S_ISDIR(mode)
            if is_link:
                try:
                    with self.lock:
                        is_dir = stat.S_ISDIR(self.sftp.stat(full).st_mode or 0)
                except OSError:
                    pass
            out.append(RemoteEntry(a.filename, full, is_dir, is_link, a.st_size or 0,
                                   a.st_mtime or 0, mode, a.st_uid or 0, a.st_gid or 0))
        out.sort(key=lambda e: (not e.is_dir, e.name.lower()))
        return out

    def stat(self, path: str):
        with self.lock:
            return self.sftp.stat(path)

    def exists(self, path: str) -> bool:
        try:
            self.stat(path)
            return True
        except OSError:
            return False

    def normalize(self, path: str) -> str:
        with self.lock:
            return self.sftp.normalize(path)

    def rename(self, src: str, dst: str) -> None:
        with self.lock:
            try:
                self.sftp.posix_rename(src, dst)
            except (OSError, paramiko.SSHException):
                self.sftp.rename(src, dst)

    def mkdir(self, path: str) -> None:
        with self.lock:
            self.sftp.mkdir(path)

    def makedirs(self, path: str) -> None:
        parts = []
        cur = path
        while cur not in ("", "/") and not self.exists(cur):
            parts.append(cur)
            cur = posixpath.dirname(cur)
        for p in reversed(parts):
            try:
                self.mkdir(p)
            except OSError:
                # another worker may have created it a moment ago
                if not self.exists(p):
                    raise

    def chmod(self, path: str, mode: int) -> None:
        with self.lock:
            self.sftp.chmod(path, mode)

    def remove(self, path: str) -> None:
        """Delete a file, or a directory recursively."""
        st = self.sftp.lstat(path)
        if stat.S_ISDIR(st.st_mode or 0):
            for e in self.listdir(path):
                if e.is_dir and not e.is_link:
                    self.remove(e.path)
                else:
                    with self.lock:
                        self.sftp.remove(e.path)
            with self.lock:
                self.sftp.rmdir(path)
        else:
            with self.lock:
                self.sftp.remove(path)

    def walk_files(self, path: str):
        """Yield (remote_path, size, mtime) for every file below a directory."""
        for e in self.listdir(path):
            if e.is_dir and not e.is_link:
                yield from self.walk_files(e.path)
            elif not e.is_link:
                yield e.path, e.size, e.mtime
