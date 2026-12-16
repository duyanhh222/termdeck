"""Recognise file paths in terminal output and resolve them to real files.

Kept free of GTK imports so it can be unit-tested.
"""

from __future__ import annotations

import os
import re
import urllib.parse

_SEG = r"[\w\-.+@~]+"
# 1) /abs, ~/home, ./rel, ../rel   2) rel/with/slash   3) bare name.ext
# each optionally followed by :line or :line:col
PATH_RE = (
    r"(?<![\w/:.@~+-])"
    r"(?:"
    rf"(?:~|\.{{1,2}})?/(?:{_SEG}/?)+"
    rf"|{_SEG}/(?:{_SEG}/?)*"
    r"|[\w\-+@][\w\-.+@]*\.[A-Za-z]\w{0,9}"
    r")"
    r"(?::\d+(?::\d+)?)?"
)

_LOC = re.compile(r"^(.*?)(?::(\d+)(?::(\d+))?)?$")
_TRAIL = ".,:;)]}'\""


def split_location(text: str) -> tuple[str, int | None]:
    """'src/a.py:12:3' -> ('src/a.py', 12)."""
    m = _LOC.match(text)
    path, line = m.group(1), m.group(2)
    return (path, int(line)) if line else (text, None)


def from_file_uri(uri: str) -> tuple[str, str]:
    """'file://host/p%20q' -> ('host', '/p q')."""
    p = urllib.parse.urlparse(uri)
    return p.netloc, urllib.parse.unquote(p.path)


def _expand(path: str, cwd: str | None) -> str:
    if path == "~" or path.startswith("~/"):
        return os.path.expanduser(path)
    if not os.path.isabs(path):
        return os.path.normpath(os.path.join(cwd or os.path.expanduser("~"), path))
    return path


def resolve_local(text: str, cwd: str | None) -> tuple[str, int | None] | None:
    """Return (existing absolute path, line) for a matched string, else None.

    Tries the text as-is first (a file may really be called 'a:1'), then
    without the :line suffix, then with trailing punctuation removed.
    """
    seen = set()
    cand = text
    while cand and cand not in seen:
        seen.add(cand)
        for path, line in ((cand, None), split_location(cand)):
            full = _expand(path, cwd)
            if os.path.exists(full):
                return full, line
        cand = cand[:-1] if cand[-1] in _TRAIL else ""
    return None
