"""termdeck-askpass: answers the password prompt of one `ssh` launched by TermDeck.

`ssh` runs this program (SSH_ASKPASS + SSH_ASKPASS_REQUIRE=force) for every
prompt. Rules:

* The app writes a one-shot ticket file naming the host id and passes the
  ticket name in TERMDECK_ASKPASS_TICKET. The ticket is deleted the first time
  it is used, so a saved password is offered at most once per connection
  (a rejected password is never retried).
* Only password / passphrase prompts are answered from the keyring.
* Every other prompt (host key confirmation, 2FA code, a second password
  prompt) is asked on the controlling terminal, so the user answers it in the
  tab exactly as with a plain `ssh`.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_SECRET_PROMPT = re.compile(r"(password|passphrase)[^\n]*:\s*$", re.I)
_CONFIRM_PROMPT = re.compile(r"(yes/no|fingerprint|continue connecting)", re.I)


def ticket_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/termdeck-{os.getuid()}"
    return Path(base) / "termdeck" / "askpass"


def create_ticket(host_id: str) -> str:
    d = ticket_dir()
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    name = os.urandom(16).hex()
    fd = os.open(d / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(host_id)
    return name


def take_ticket(name: str) -> str | None:
    """Return the host id of a ticket and destroy it. None when unknown or used."""
    if not name or not re.fullmatch(r"[0-9a-f]{32}", name):
        return None
    path = ticket_dir() / name
    try:
        host_id = path.read_text().strip()
        path.unlink()
    except OSError:
        return None
    return host_id or None


def is_secret_prompt(prompt: str) -> bool:
    return bool(_SECRET_PROMPT.search(prompt)) and not _CONFIRM_PROMPT.search(prompt)


def ask_on_tty(prompt: str) -> str | None:
    """Ask on the controlling terminal; echo only for confirmation prompts."""
    echo = bool(_CONFIRM_PROMPT.search(prompt)) or not is_secret_prompt(prompt) and \
        "code" not in prompt.lower() and "otp" not in prompt.lower()
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return None
    import termios

    with os.fdopen(fd, "r+b", buffering=0) as tty:
        old = termios.tcgetattr(fd)
        try:
            if not echo:
                new = termios.tcgetattr(fd)
                new[3] &= ~termios.ECHO
                termios.tcsetattr(fd, termios.TCSAFLUSH, new)
            tty.write(prompt.encode())
            line = b""
            while not line.endswith(b"\n"):
                ch = tty.read(1)
                if not ch:
                    break
                line += ch
            if not echo:
                tty.write(b"\n")
        finally:
            termios.tcsetattr(fd, termios.TCSAFLUSH, old)
    return line.decode(errors="replace").rstrip("\r\n")


def ask_gui(prompt: str) -> str | None:
    """No terminal (background connection): ask with a zenity dialog."""
    import subprocess

    title = "TermDeck — SSH"
    if _CONFIRM_PROMPT.search(prompt):
        # Never auto-accept host keys; with no terminal we refuse unknown keys.
        args = ["zenity", "--question", "--title", title, "--text", prompt, "--no-markup"]
        r = subprocess.run(args, capture_output=True, text=True)
        return "yes" if r.returncode == 0 else "no"
    hidden = is_secret_prompt(prompt) or "code" in prompt.lower()
    args = ["zenity", "--entry", "--title", title, "--text", prompt.strip()]
    if hidden:
        args.append("--hide-text")
    try:
        r = subprocess.run(args, capture_output=True, text=True)
    except OSError:
        return None
    if r.returncode != 0:
        return None
    return r.stdout.rstrip("\n")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    prompt = argv[1] if len(argv) > 1 else "Password: "
    if is_secret_prompt(prompt):
        host_id = take_ticket(os.environ.get("TERMDECK_ASKPASS_TICKET", ""))
        if host_id:
            from termdeck.ssh import keyring

            secret = keyring.lookup(host_id)
            if secret is not None:
                sys.stdout.write(secret + "\n")
                return 0
    answer = ask_on_tty(prompt)
    if answer is None and os.environ.get("TERMDECK_ASKPASS_GUI") == "1":
        answer = ask_gui(prompt)
    if answer is None:
        return 1
    sys.stdout.write(answer + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
