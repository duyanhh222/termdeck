import os
import re

import pytest

from termdeck.terminal.links import PATH_RE, from_file_uri, resolve_local, split_location

RX = re.compile(PATH_RE)


def found(line):
    return [m.group(0) for m in RX.finditer(line)]


@pytest.mark.parametrize("line,expect", [
    ("cat /etc/hosts now", ["/etc/hosts"]),
    ("edit ~/.bashrc", ["~/.bashrc"]),
    ("see ./run.sh and ../x/y.txt", ["./run.sh", "../x/y.txt"]),
    ("  src/app/main.py:42:7: error", ["src/app/main.py:42:7"]),
    ("modified:   README.md", ["README.md"]),
    ('File "/tmp/a.py", line 3', ["/tmp/a.py"]),
    ("drwxr-xr-x 2 me me 4096 docs/", ["docs/"]),
])
def test_matches(line, expect):
    assert found(line) == expect


@pytest.mark.parametrize("line", ["hello world", "total 42", "v1.2.3", "10:30:05"])
def test_plain_words_do_not_match(line):
    assert found(line) == []


def test_split_location():
    assert split_location("a/b.py:12:3") == ("a/b.py", 12)
    assert split_location("a/b.py:12") == ("a/b.py", 12)
    assert split_location("a/b.py") == ("a/b.py", None)


def test_file_uri():
    assert from_file_uri("file://box/tmp/a%20b.txt") == ("box", "/tmp/a b.txt")


def test_resolve(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    f = tmp_path / "src" / "main.py"
    f.write_text("x")
    cwd = str(tmp_path)
    assert resolve_local("src/main.py", cwd) == (str(f), None)
    assert resolve_local("src/main.py:42:7", cwd) == (str(f), 42)
    assert resolve_local("./src/main.py.", cwd) == (str(f), None)
    assert resolve_local("src/main.py:42:", cwd) == (str(f), 42)
    assert resolve_local(str(f), "/nowhere") == (str(f), None)
    assert resolve_local("src", cwd) == (str(tmp_path / "src"), None)
    assert resolve_local("src/missing.py", cwd) is None
    monkeypatch.setenv("HOME", cwd)
    assert resolve_local("~/src/main.py", "/") == (str(f), None)


def test_resolve_prefers_literal_name(tmp_path):
    odd = tmp_path / "a:1"
    odd.write_text("x")
    assert resolve_local("a:1", str(tmp_path)) == (str(odd), None)
