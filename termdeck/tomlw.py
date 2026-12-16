"""Minimal TOML writer for our own config files (tomllib only reads).

Supports: top-level scalars, tables, arrays of tables, nested tables one or
more levels deep, and arrays of scalars. That is all config.toml and
hosts.toml use.
"""

from __future__ import annotations

import json
from typing import Any


def _key(k: str) -> str:
    if k and all(c.isalnum() or c in "-_" for c in k):
        return k
    return json.dumps(k, ensure_ascii=False)


def _value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    raise TypeError(f"cannot write {type(v).__name__} to TOML")


def _is_table_array(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, dict) for x in v)


def dumps(data: dict, _prefix: str = "") -> str:
    lines: list[str] = []
    for k, v in data.items():
        if v is None or isinstance(v, dict) or _is_table_array(v):
            continue
        lines.append(f"{_key(k)} = {_value(v)}")
    for k, v in data.items():
        name = f"{_prefix}.{_key(k)}" if _prefix else _key(k)
        if isinstance(v, dict):
            body = dumps(v, name)
            scalars = any(not isinstance(x, dict) and not _is_table_array(x) and x is not None
                          for x in v.values())
            if scalars or not v:
                lines.append(f"\n[{name}]")
            lines.append(body.rstrip("\n"))
        elif _is_table_array(v):
            for item in v:
                lines.append(f"\n[[{name}]]")
                lines.append(dumps(item, name).rstrip("\n"))
    return "\n".join(x for x in lines if x != "").lstrip("\n") + "\n"
