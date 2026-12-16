"""Split an `ssh` command line into connection options, destination and remote command.

Only the options that decide *where* and *how* to connect are kept in
`options`, so they can be replayed with `ssh -G`, `ssh -O check` or a
side-channel `ssh -s sftp` that rides the same control socket.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Flags taking an argument (from ssh(1)).
_WITH_ARG = set("BbcDEeFIiJLlmOoPpQRSWw")
# Flags with an argument that matter for resolving the connection.
_KEEP_WITH_ARG = set("BbcFIiJlmoPpS")
# Argument-less flags that matter for resolving the connection.
_KEEP_FLAGS = set("46AaCKkXxYy")


@dataclass
class SshCommand:
    destination: str = ""
    options: list[str] = field(default_factory=list)
    command: list[str] = field(default_factory=list)
    # True when the invocation is not an interactive login (ssh -G, -O, -V, -Q...).
    non_login: bool = False


def parse_ssh_argv(args: list[str]) -> SshCommand:
    """Parse arguments that follow the `ssh` program name."""
    out = SshCommand()
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if not a.startswith("-") or a == "-":
            break
        j = 1
        while j < len(a):
            flag = a[j]
            if flag in _WITH_ARG:
                if j + 1 < len(a):
                    value = a[j + 1:]
                else:
                    i += 1
                    value = args[i] if i < len(args) else ""
                if flag in _KEEP_WITH_ARG:
                    out.options += [f"-{flag}", value]
                if flag in "OQW":
                    out.non_login = True
                break
            if flag in _KEEP_FLAGS:
                out.options.append(f"-{flag}")
            if flag in "GVN" or flag == "f":
                out.non_login = True
            j += 1
        i += 1
    if i < len(args):
        out.destination = args[i]
        out.command = args[i + 1:]
    else:
        out.non_login = True
    return out
