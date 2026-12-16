"""Phase 0 spikes 2 + 3: control socket discovery and paramiko SFTP over `ssh -s sftp`.

1. Start a local sshd.
2. Start a master `ssh` the way the shell wrapper would (ControlMaster=auto, %C path).
3. From the master's PID only, recover the socket path and run `-O check`.
4. Open SFTP over a socketpair wired to `ssh -S <sock> -s host sftp`, list a dir,
   upload and download a 100 MB file, compare checksums.
"""

import hashlib
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "sshd"))

import paramiko  # noqa: E402

import local_sshd  # noqa: E402

srv = local_sshd.start()
rt = Path(os.environ["XDG_RUNTIME_DIR"]) / "termdeck-spike"
rt.mkdir(mode=0o700, exist_ok=True)
opts = ["-o", "ControlMaster=auto", "-o", f"ControlPath={rt}/cm-%C", "-o", "ControlPersist=60"]
try:
    master = subprocess.Popen(["ssh", *opts, *srv.ssh_base(), "sleep", "30"],
                              stdin=subprocess.DEVNULL)
    time.sleep(1.5)

    # --- spike 3: from PID to socket -------------------------------------------------
    argv = Path(f"/proc/{master.pid}/cmdline").read_bytes().split(b"\0")[:-1]
    argv = [a.decode() for a in argv]
    print("cmdline:", argv)
    from termdeck.ssh.argparse_ssh import parse_ssh_argv  # noqa: E402
    parsed = parse_ssh_argv(argv[1:])
    print("parsed:", parsed)
    g = subprocess.run(["ssh", "-G", *parsed.options, parsed.destination],
                       capture_output=True, text=True, check=True).stdout
    conf = dict(line.split(" ", 1) for line in g.splitlines() if " " in line)
    print("ssh -G controlpath:", conf.get("controlpath"))
    chk = subprocess.run(["ssh", *parsed.options, "-O", "check", parsed.destination],
                         capture_output=True, text=True)
    print("-O check rc:", chk.returncode, chk.stderr.strip())
    sock = conf["controlpath"]
    assert os.path.exists(sock), "socket path from ssh -G does not exist"

    # --- spike 2: paramiko over ssh stdio --------------------------------------------
    a, b = socket.socketpair()
    t0 = time.time()
    sub = subprocess.Popen(["ssh", "-S", sock, "-o", "BatchMode=yes", "-s", parsed.destination,
                            "sftp"], stdin=b, stdout=b, close_fds=True)
    b.close()
    class _Sock(socket.socket):
        def get_name(self):
            return "ssh-stdio"

        def recv_ready(self):
            import select
            return bool(select.select([self], [], [], 0)[0])
    sftp = paramiko.SFTPClient(_Sock(fileno=a.detach()))
    print(f"sftp open in {(time.time() - t0) * 1000:.0f} ms; cwd listing:",
          sorted(sftp.listdir("."))[:5])
    src = srv.root / "big.bin"
    with open(src, "wb") as f:
        f.write(os.urandom(100 * 1024 * 1024))
    t0 = time.time()
    sftp.put(str(src), str(srv.root / "up.bin"))
    t1 = time.time()
    sftp.get(str(srv.root / "up.bin"), str(srv.root / "down.bin"))
    t2 = time.time()

    def md5(p):
        return hashlib.md5(Path(p).read_bytes()).hexdigest()

    print(f"put {100 / (t1 - t0):.0f} MB/s, get {100 / (t2 - t1):.0f} MB/s,",
          "checksum", "OK" if md5(src) == md5(srv.root / "down.bin") else "MISMATCH")
    sftp.close()
    sub.wait(5)
    subprocess.run(["ssh", "-S", sock, "-O", "exit", parsed.destination], capture_output=True)
    master.wait(5)
    print("SPIKE OK")
finally:
    srv.stop()
    for p in srv.root.glob("*.bin"):
        p.unlink()
