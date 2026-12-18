"""One pseudo-terminal per tab: ConPTY (pywinpty) on Windows, a Unix pty elsewhere.

Both classes expose the same small interface so the server never asks which
platform it runs on:

    pid, read() -> bytes (b"" at end), write(bytes), resize(cols, rows),
    alive, exit_code, kill()
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

WINDOWS = os.name == "nt"


class PosixPty:
    def __init__(self, argv: list[str], cwd: str, env: dict[str, str], cols: int, rows: int):
        import fcntl
        import pty
        import struct
        import termios

        self.pid, self.fd = pty.fork()
        if self.pid == 0:                                  # child: only exec from here
            try:
                os.chdir(cwd)
            except OSError:
                pass
            try:
                os.execvpe(argv[0], argv, env)
            except OSError as e:
                os.write(2, f"{argv[0]}: {e.strerror}\r\n".encode())
            os._exit(127)
        self._ioctl = lambda c, r: fcntl.ioctl(self.fd, termios.TIOCSWINSZ,
                                                struct.pack("HHHH", r, c, 0, 0))
        self._ioctl(cols, rows)
        self.exit_code: int | None = None

    def read(self) -> bytes:
        try:
            return os.read(self.fd, 65536)
        except OSError:
            return b""

    def write(self, data: bytes) -> None:
        try:
            while data:
                n = os.write(self.fd, data)
                data = data[n:]
        except OSError:
            pass

    def resize(self, cols: int, rows: int) -> None:
        try:
            self._ioctl(cols, rows)
        except OSError:
            pass

    @property
    def alive(self) -> bool:
        if self.exit_code is not None:
            return False
        try:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            self.exit_code = -1
            return False
        if pid == 0:
            return True
        self.exit_code = os.waitstatus_to_exitcode(status)
        return False

    def kill(self) -> None:
        if self.alive:
            try:
                os.killpg(os.getpgid(self.pid), signal.SIGHUP)
            except OSError:
                pass
        try:
            os.close(self.fd)
        except OSError:
            pass


class WinPty:
    def __init__(self, argv: list[str], cwd: str, env: dict[str, str], cols: int, rows: int):
        from winpty import PtyProcess

        # A PyInstaller build points the DLL search path at its own folder and
        # child processes inherit that: shells then load our bundled DLLs and
        # die at start. Spawn with the default search path, then put ours back.
        bundle = getattr(sys, "_MEIPASS", None)
        k32 = None
        if bundle:
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.SetDllDirectoryW(None)
        try:
            self.proc = PtyProcess.spawn(argv, cwd=cwd if os.path.isdir(cwd) else None, env=env,
                                         dimensions=(rows, cols))
        finally:
            if k32 is not None:
                k32.SetDllDirectoryW(bundle)
        self.pid = self.proc.pid
        self.exit_code: int | None = None

    def read(self) -> bytes:
        try:
            data = self.proc.read(65536)
        except (EOFError, OSError):
            return b""
        return data.encode("utf-8", "replace") if isinstance(data, str) else data

    def write(self, data: bytes) -> None:
        try:
            self.proc.write(data.decode("utf-8", "replace"))
        except (EOFError, OSError):
            pass

    def resize(self, cols: int, rows: int) -> None:
        try:
            self.proc.setwinsize(rows, cols)
        except Exception:
            pass

    @property
    def alive(self) -> bool:
        if self.exit_code is not None:
            return False
        if self.proc.isalive():
            return True
        self.exit_code = self.proc.exitstatus if self.proc.exitstatus is not None else -1
        return False

    def kill(self) -> None:
        try:
            self.proc.terminate(force=True)
        except Exception:
            pass


def spawn(argv: list[str], cwd: str, env: dict[str, str], cols: int = 80, rows: int = 24):
    cls = WinPty if WINDOWS else PosixPty
    return cls(argv, cwd, env, max(2, cols), max(2, rows))


# ---------------------------------------------------------------- shells ----

def _first(*candidates: str) -> str | None:
    for c in candidates:
        if not c:
            continue
        p = shutil.which(c) if not os.path.isabs(c) else (c if os.path.exists(c) else None)
        if p:
            return p
    return None


def available_shells() -> list[dict]:
    """Shells offered in the "new tab" menu: id, name, argv."""
    out: list[dict] = []

    def add(sid: str, name: str, argv: list[str] | None):
        if argv and argv[0]:
            out.append({"id": sid, "name": name, "argv": argv})

    if WINDOWS:
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        sysroot = os.environ.get("SystemRoot", r"C:\Windows")
        add("pwsh", "PowerShell 7", [_first("pwsh.exe") or "", "-NoLogo"])
        add("powershell", "Windows PowerShell",
            [_first("powershell.exe", rf"{sysroot}\System32\WindowsPowerShell\v1.0\powershell.exe")
             or "", "-NoLogo"])
        add("cmd", "Command Prompt", [_first("cmd.exe", rf"{sysroot}\System32\cmd.exe") or ""])
        add("gitbash", "Git Bash",
            [_first(rf"{pf}\Git\bin\bash.exe", rf"{pf} (x86)\Git\bin\bash.exe") or "", "-l", "-i"])
        add("wsl", "WSL", [_first("wsl.exe", rf"{sysroot}\System32\wsl.exe") or ""])
    else:
        seen = set()
        for sid, path in (("default", os.environ.get("SHELL", "")), ("bash", "bash"),
                          ("zsh", "zsh"), ("fish", "fish"), ("sh", "sh")):
            p = _first(path)
            if p and os.path.realpath(p) not in seen:
                seen.add(os.path.realpath(p))
                add(sid if sid != "default" else Path(p).name, Path(p).name, [p])
    return out


def default_shell(configured: str = "") -> list[str]:
    shells = available_shells()
    for s in shells:
        if configured and configured in (s["id"], s["argv"][0]):
            return s["argv"]
    if configured and _first(configured):
        return [_first(configured)]
    if shells:
        return shells[0]["argv"]
    return ["cmd.exe"] if WINDOWS else ["/bin/sh"]


def terminal_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.update({"TERM": "xterm-256color", "COLORTERM": "truecolor", "TERM_PROGRAM": "TermDeck"})
    for k in ("TERMDECK_TOKEN",):
        env.pop(k, None)
    if extra:
        env.update(extra)
    return env


def ssh_program() -> str | None:
    """OpenSSH client: on PATH, or the copy Windows ships in System32\\OpenSSH."""
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    return _first("ssh", rf"{sysroot}\System32\OpenSSH\ssh.exe" if WINDOWS else "")


def run_hidden(argv: list[str], **kw) -> subprocess.CompletedProcess:
    """subprocess.run without flashing a console window on Windows."""
    if WINDOWS:
        kw.setdefault("creationflags", 0x08000000)          # CREATE_NO_WINDOW
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    return subprocess.run(argv, **kw)


if __name__ == "__main__":                                   # quick manual check
    print(available_shells(), file=sys.stderr)
