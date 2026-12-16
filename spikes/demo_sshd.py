"""Start a throw-away sshd for manual/demo runs; prints the ssh command, runs until killed."""
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "sshd"))
import local_sshd  # noqa: E402

srv = local_sshd.start(root=Path("/tmp/td/sshd"))
print("ssh " + " ".join(srv.ssh_base()), flush=True)
signal.signal(signal.SIGTERM, lambda *_: (srv.stop(), sys.exit(0)))
try:
    while True:
        time.sleep(1)
finally:
    srv.stop()
