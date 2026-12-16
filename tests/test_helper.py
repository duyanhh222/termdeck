"""termdeck-helper must reject anything outside its fixed subcommands, before doing work."""
import subprocess
from pathlib import Path

HELPER = str(Path(__file__).resolve().parents[1] / "data" / "termdeck-helper")


def run(*args):
    return subprocess.run([HELPER, *args], capture_output=True, text=True)


def test_rejects_unknown_and_paths():
    for args in (["rm", "-rf", "/"], ["/etc/passwd"], ["apt-clean", "/tmp/x"],
                 ["journal-vacuum", "../x"], ["journal-vacuum", "0"], ["journal-vacuum", "9999"],
                 ["apt-clean", ";", "apt-clean"], [], ["apt-clean;rm"]):
        r = run(*args)
        assert r.returncode == 2, (args, r.stderr)


def test_valid_but_not_root():
    r = run("apt-clean", ";", "journal-vacuum", "7")
    assert r.returncode == 3 and "root" in r.stderr
