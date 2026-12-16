import os
import subprocess

from termdeck.monitor.disk import DiskScanner, file_type


def make(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(size))


def test_sizes_match_du_and_hardlinks_once(tmp_path):
    make(tmp_path / "a/big.mp4", 300_000)
    make(tmp_path / "a/b/c.txt", 5000)
    make(tmp_path / "d.log", 70_000)
    os.link(tmp_path / "a/big.mp4", tmp_path / "hard.mp4")
    os.symlink("/usr", tmp_path / "link")
    res = DiskScanner(str(tmp_path)).run()
    du = int(subprocess.run(["du", "-sx", "-B1", str(tmp_path)], capture_output=True,
                            text=True).stdout.split()[0])
    own = os.lstat(tmp_path).st_blocks * 512
    assert abs((res.root.size + own) - du) <= 4096
    assert res.root.size < 10_000_000            # the symlink to /usr was not followed
    assert res.largest[0][1].endswith(".mp4")
    assert res.by_type["Video"][1] == 1          # hard link counted once
    assert res.done


def test_unreadable_and_cancel(tmp_path):
    make(tmp_path / "x/f", 10)
    locked = tmp_path / "locked"
    locked.mkdir()
    os.chmod(locked, 0)
    try:
        res = DiskScanner(str(tmp_path)).run()
        assert str(locked) in res.unreadable
    finally:
        os.chmod(locked, 0o700)
    s = DiskScanner(str(tmp_path))
    s.cancel()
    assert not s.run().done


def test_file_type():
    assert file_type("A.MKV") == "Video" and file_type("x.unknown") == "Khác"


def test_many_files_bounded_and_totals_kept(tmp_path, monkeypatch):
    import termdeck.monitor.disk as disk
    monkeypatch.setattr(disk, "MIN_FILE", 0)
    FILES_PER_DIR = disk.FILES_PER_DIR
    for i in range(80):
        make(tmp_path / f"f{i:03}", 5000 + i)
    res = DiskScanner(str(tmp_path)).run()
    ents = res.root.entries()
    files = [e for e in ents if not e.is_dir and not e.is_other]
    other = [e for e in ents if e.is_other]
    assert len(files) == FILES_PER_DIR and len(other) == 1 and other[0].name.startswith(f"({30 + 50 - FILES_PER_DIR}")
    assert sum(e.size for e in ents) == res.root.size
    biggest = max(files, key=lambda e: e.size)
    assert res.root.find(biggest.path) is not None
    res.root.remove_child(res.root.find(biggest.path))
    assert res.root.size == sum(e.size for e in res.root.entries())
