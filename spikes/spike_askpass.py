"""Phase 0 spike 4: ssh takes a saved secret from the keyring via termdeck-askpass.

Case 1: correct passphrase in keyring -> logs in without typing.
Case 2: wrong passphrase in keyring -> used once, then the prompt falls back to
        the terminal, where we type the right one.
"""
import os
import pty
import select
import sys
import time
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(repo), str(repo / "tests" / "sshd")]
import local_sshd  # noqa: E402
from termdeck.ssh import askpass, keyring  # noqa: E402

PASS = "correct horse"
HID = "termdeck-spike-test"


def run(stored, typed=None):
    keyring.store(HID, "spike test", stored)
    ticket = askpass.create_ticket(HID)
    env = dict(os.environ, SSH_ASKPASS=str(repo / "data" / "termdeck-askpass"),
               SSH_ASKPASS_REQUIRE="force", TERMDECK_ASKPASS_TICKET=ticket)
    env.pop("SSH_AUTH_SOCK", None)
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe("ssh", ["ssh", *srv.ssh_base(), "echo", "LOGGED_IN"], env)
    out = b""
    deadline = time.time() + 15
    typed_done = False
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                chunk = os.read(fd, 1024)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
            if typed and not typed_done and b"passphrase" in out.lower():
                os.write(fd, typed.encode() + b"\n")
                typed_done = True
    os.waitpid(pid, 0)
    return out.decode(errors="replace")


srv = local_sshd.start(passphrase=PASS)
try:
    o1 = run(PASS)
    print("case1:", "OK" if "LOGGED_IN" in o1 and "assphrase" not in o1 else "FAIL", repr(o1[-80:]))
    o2 = run("wrong", typed=PASS)
    print("case2:", "OK" if "LOGGED_IN" in o2 and "assphrase" in o2 else "FAIL", repr(o2[-160:]))
    print("ticket dir empty:", not any(askpass.ticket_dir().iterdir()))
finally:
    keyring.clear(HID)
    srv.stop()
    print("keyring cleared:", keyring.lookup(HID) is None)
