import hashlib
import os
import threading
import time

from termdeck.ssh.sftp import SftpSession
from termdeck.ssh.transfers import (BOTH, CANCELLED, DONE, OVERWRITE, SKIP, SKIPPED, TransferQueue)


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def wait(q, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if q.active_count() == 0:
            return
        time.sleep(0.05)
    raise AssertionError("transfers did not finish")


def args(master):
    sock, dest = master
    return ["-S", sock, "-o", "BatchMode=yes", dest]


def test_sftp_ops(master, tmp_path):
    s = SftpSession(args(master)).open()
    d = str(tmp_path / "r")
    s.makedirs(d + "/a/b")
    with s.sftp.open(d + "/a/b/f.txt", "w") as f:
        f.write(b"hello")
    names = [e.name for e in s.listdir(d + "/a/b")]
    assert names == ["f.txt"]
    s.rename(d + "/a/b/f.txt", d + "/a/g.txt")
    s.chmod(d + "/a/g.txt", 0o600)
    assert oct(s.stat(d + "/a/g.txt").st_mode & 0o777) == "0o600"
    s.remove(d + "/a")
    assert not s.exists(d + "/a")
    s.close()


def test_upload_download_dir_and_checksum(master, tmp_path):
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    for i in range(30):
        (src / "sub" / f"f{i}.bin").write_bytes(os.urandom(1000 + i * 37))
    (src / "big.bin").write_bytes(os.urandom(5 * 1024 * 1024))
    remote = tmp_path / "remote"
    remote.mkdir()
    q = TransferQueue(parallel=2, resume_path=tmp_path / "r.json")
    [job] = q.upload([str(src)], str(remote), args(master), "k", "test")
    wait(q)
    assert job.state == DONE, job.error
    assert md5(remote / "src/big.bin") == md5(src / "big.bin")
    assert len(list((remote / "src/sub").iterdir())) == 30
    assert not list(remote.rglob("*.termdeck-part"))
    # and back down
    lister = SftpSession(args(master)).open()
    dl = tmp_path / "dl"
    dl.mkdir()
    [job2] = q.download([(str(remote / "src"), True, 0, 0)], str(dl), args(master), "k", "test",
                        lister=lister)
    wait(q)
    assert job2.state == DONE, job2.error
    assert md5(dl / "src/big.bin") == md5(src / "big.bin")
    assert (dl / "src/sub/f29.bin").read_bytes() == (src / "sub/f29.bin").read_bytes()


def test_conflict_decisions(master, tmp_path):
    (tmp_path / "a.txt").write_text("new")
    remote = tmp_path / "remote"
    remote.mkdir()
    (remote / "a.txt").write_text("old")
    decisions = iter([(SKIP, False), (BOTH, False), (OVERWRITE, False)])
    q = TransferQueue(resolver=lambda job, info: next(decisions), resume_path=tmp_path / "r.json")
    [j] = q.upload([str(tmp_path / "a.txt")], str(remote), args(master), "k", "t")
    wait(q)
    assert j.state == SKIPPED and (remote / "a.txt").read_text() == "old"
    [j] = q.upload([str(tmp_path / "a.txt")], str(remote), args(master), "k", "t")
    wait(q)
    assert (remote / "a (1).txt").read_text() == "new"
    [j] = q.upload([str(tmp_path / "a.txt")], str(remote), args(master), "k", "t")
    wait(q)
    assert (remote / "a.txt").read_text() == "new"


def test_cancel_removes_part(master, tmp_path):
    (tmp_path / "big").write_bytes(os.urandom(60 * 1024 * 1024))
    remote = tmp_path / "remote"
    remote.mkdir()
    q = TransferQueue(resume_path=tmp_path / "r.json")
    [j] = q.upload([str(tmp_path / "big")], str(remote), args(master), "k", "t")
    while j.done_bytes == 0 and j.active:
        time.sleep(0.01)
    q.cancel(j)
    wait(q)
    assert j.state == CANCELLED
    assert not list(remote.iterdir())


def test_resume_after_partial(master, tmp_path):
    data = os.urandom(3 * 1024 * 1024)
    src = tmp_path / "f.bin"
    src.write_bytes(data)
    remote = tmp_path / "remote"
    remote.mkdir()
    q = TransferQueue(resume_path=tmp_path / "r.json")
    # Simulate an interrupted upload: part file holds the first 1 MB, resume record present.
    (remote / "f.bin.termdeck-part").write_bytes(data[:1024 * 1024])
    from termdeck.ssh.transfers import Job, UP
    probe = Job(UP, str(src), str(remote / "f.bin"), "k", "t", [], size=len(data),
                src_mtime=os.stat(src).st_mtime)
    q._mark_resume(probe, True)
    [j] = q.upload([str(src)], str(remote), args(master), "k", "t")
    wait(q)
    assert j.state == DONE and (remote / "f.bin").read_bytes() == data
