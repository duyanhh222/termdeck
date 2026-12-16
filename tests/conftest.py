import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "sshd")]

import pytest  # noqa: E402


@pytest.fixture
def sshd():
    import local_sshd
    srv = local_sshd.start()
    yield srv
    srv.stop()


@pytest.fixture
def master(sshd, tmp_path):
    """A running ControlMaster to the test sshd; yields (socket, destination)."""
    import subprocess
    import time
    sock = str(tmp_path / "cm")
    # SendEnv as the TermDeck ssh wrapper adds it: the master decides what env is sent
    p = subprocess.Popen(["ssh", "-o", "ControlMaster=yes", "-o", f"ControlPath={sock}",
                          "-o", "SendEnv=LC_TERMDECK_PANE",
                          "-N", *sshd.ssh_base()], stdin=subprocess.DEVNULL)
    for _ in range(100):
        if Path(sock).exists():
            break
        time.sleep(0.05)
    yield sock, "testhost"
    subprocess.run(["ssh", "-S", sock, "-O", "exit", "x"], capture_output=True)
    p.wait(5)
