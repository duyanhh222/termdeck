"""HostStore: saved SSH hosts (PLAN 10.6-10.8).

* hosts.toml (mode 600) holds everything except secrets;
* secrets live only in GNOME Keyring, keyed by host id;
* hosts-state.json keeps Recent, Unsaved (captured from typed ssh) and the
  "don't ask again" list.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import time
import tomllib
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from termdeck import paths, tomlw

COLORS = ["#e01b24", "#ff7800", "#f6d32d", "#33d17a", "#3584e4", "#9141ac", "#986a44", "#77767b"]
UNSAVED_DAYS = 7
RECENT_MAX = 5


@dataclass
class Host:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str = ""
    address: str = ""
    user: str = ""
    port: int = 22
    auth: str = "default"          # default | key | password
    identity: str = ""
    save_secret: bool = False      # a password/passphrase is in the keyring
    group: str = ""
    color: str = ""
    jump: str = ""                 # id of another saved host
    start_dir: str = ""
    post_command: str = ""

    @property
    def label(self) -> str:
        return self.name or self.address

    def initials(self) -> str:
        words = re.findall(r"[A-Za-z0-9]+", self.label)
        if len(words) >= 2:
            return (words[0][0] + words[1][0]).upper()
        return (self.label[:2] or "?").upper()

    def target_string(self) -> str:
        s = f"{self.user}@{self.address}" if self.user else self.address
        return f"{s}:{self.port}" if self.port and self.port != 22 else s

    def to_dict(self) -> dict:
        d = asdict(self)
        return {k: v for k, v in d.items() if v not in ("", None) or k in ("id", "address")}

    @classmethod
    def from_dict(cls, d: dict) -> "Host":
        names = {f.name for f in fields(cls)}
        h = cls(**{k: v for k, v in d.items() if k in names})
        h.port = int(h.port or 22)
        return h


def parse_target(text: str) -> tuple[str, str, int | None]:
    """'user@host:port' / 'ssh -p 2222 user@host' / 'host' -> (user, host, port)."""
    text = text.strip()
    if text.startswith("ssh "):
        try:
            argv = shlex.split(text)[1:]
        except ValueError:
            argv = text.split()[1:]
        from termdeck.ssh.argparse_ssh import parse_ssh_argv
        cmd = parse_ssh_argv(argv)
        port = None
        user = ""
        for i, o in enumerate(cmd.options):
            if o == "-p" and i + 1 < len(cmd.options):
                port = int(cmd.options[i + 1])
            if o == "-l" and i + 1 < len(cmd.options):
                user = cmd.options[i + 1]
        u, h, p = parse_target(cmd.destination)
        return u or user, h, p or port
    if text.startswith("ssh://"):
        text = text[6:]
    user, _, host = text.rpartition("@")
    port = None
    if host.startswith("["):
        m = re.match(r"\[([^\]]+)\](?::(\d+))?$", host)
        if m:
            host, port = m.group(1), int(m.group(2)) if m.group(2) else None
    elif host.count(":") == 1:
        host, _, p = host.partition(":")
        if p.isdigit():
            port = int(p)
    return user, host, port


def parse_ssh_config(path: Path | None = None, _depth: int = 0) -> list[dict]:
    """Concrete `Host` blocks (no wildcards) from ~/.ssh/config, following Include."""
    path = path or Path.home() / ".ssh/config"
    out: list[dict] = []
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return out
    cur: list[dict] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"(\S+)\s*(?:=\s*|\s+)(.*)", line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()
        if key == "include" and _depth < 4:
            for pat in shlex.split(val):
                pat = os.path.expanduser(pat)
                if not os.path.isabs(pat):
                    pat = str(Path.home() / ".ssh" / pat)
                for inc in sorted(glob.glob(pat)):
                    out += parse_ssh_config(Path(inc), _depth + 1)
            continue
        if key == "host":
            cur = []
            for alias in shlex.split(val):
                if any(c in alias for c in "*?!"):
                    continue
                block = {"alias": alias}
                cur.append(block)
                out.append(block)
            continue
        if key == "match":
            cur = []
            continue
        for block in cur:
            if key in ("hostname", "user", "port", "identityfile", "proxyjump"):
                block.setdefault(key, val.strip('"'))
    return out


class HostStore:
    def __init__(self, path: Path | None = None, state_path: Path | None = None, keyring=None):
        self.path = path or paths.config_dir() / "hosts.toml"
        self.state_path = state_path or paths.state_dir() / "hosts-state.json"
        if keyring is None:
            from termdeck.ssh import keyring as _kr
            keyring = _kr
        self.keyring = keyring
        self.hosts: list[Host] = []
        self.groups: list[str] = []
        self.state: dict = {"recent": [], "unsaved": [], "ignore": []}
        self._listeners: list = []
        self.load()

    # ------------------------------------------------------------- storage
    def load(self) -> None:
        try:
            with open(self.path, "rb") as f:
                data = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            data = {}
        self.hosts = [Host.from_dict(d) for d in data.get("host", []) if d.get("address")]
        self.groups = list(data.get("groups", []))
        for h in self.hosts:
            if h.group and h.group not in self.groups:
                self.groups.append(h.group)
        try:
            self.state.update(json.loads(self.state_path.read_text()))
        except (OSError, ValueError):
            pass
        self._expire_unsaved()

    def save(self) -> None:
        paths.ensure(self.path.parent)
        data = {"groups": self.groups, "host": [h.to_dict() for h in self.hosts]}
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("# TermDeck saved hosts. No passwords are stored here.\n")
            f.write(tomlw.dumps(data))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
        self._changed()

    def save_state(self) -> None:
        paths.ensure(self.state_path.parent)
        self.state_path.write_text(json.dumps(self.state, indent=1))
        self._changed()

    def connect(self, cb) -> None:
        self._listeners.append(cb)

    def _changed(self) -> None:
        for cb in list(self._listeners):
            cb()

    # --------------------------------------------------------------- hosts
    def get(self, host_id: str) -> Host | None:
        return next((h for h in self.hosts if h.id == host_id), None)

    def upsert(self, host: Host, secret: str | None = None) -> Host:
        if not host.color:
            host.color = COLORS[len(self.hosts) % len(COLORS)]
        if host.group and host.group not in self.groups:
            self.groups.append(host.group)
        existing = self.get(host.id)
        if existing:
            self.hosts[self.hosts.index(existing)] = host
        else:
            self.hosts.append(host)
        if secret is not None:
            if host.save_secret and secret:
                self.keyring.store(host.id, host.label, secret)
            else:
                self.keyring.clear(host.id)
        elif not host.save_secret:
            self.keyring.clear(host.id)
        self._drop_unsaved_matching(host)
        self.save()
        return host

    def remove(self, host_id: str) -> None:
        self.hosts = [h for h in self.hosts if h.id != host_id]
        self.keyring.clear(host_id)
        for h in self.hosts:
            if h.jump == host_id:
                h.jump = ""
        self.state["recent"] = [r for r in self.state["recent"] if r[0] != host_id]
        self.save()
        self.save_state()

    def duplicate(self, host_id: str) -> Host | None:
        h = self.get(host_id)
        if not h:
            return None
        d = h.to_dict()
        d.pop("id")
        d["name"] = f"{h.label} (bản sao)"
        d["save_secret"] = False
        return self.upsert(Host.from_dict(d))

    def rename_group(self, old: str, new: str) -> None:
        self.groups = [new if g == old else g for g in self.groups]
        for h in self.hosts:
            if h.group == old:
                h.group = new
        self.save()

    def delete_group(self, name: str) -> None:
        self.groups = [g for g in self.groups if g != name]
        for h in self.hosts:
            if h.group == name:
                h.group = ""
        self.save()

    def by_group(self) -> list[tuple[str, list[Host]]]:
        out = []
        for g in self.groups:
            hs = [h for h in self.hosts if h.group == g]
            out.append((g, sorted(hs, key=lambda h: h.label.lower())))
        rest = [h for h in self.hosts if not h.group]
        if rest:
            out.append(("", sorted(rest, key=lambda h: h.label.lower())))
        return out

    def search(self, text: str) -> list[Host]:
        t = text.lower().strip()
        if not t:
            return list(self.hosts)
        scored = []
        for h in self.hosts:
            hay = " ".join([h.name, h.address, h.user, h.group]).lower()
            if t in hay:
                scored.append((0 if h.label.lower().startswith(t) else 1, h.label.lower(), h))
        return [x[2] for x in sorted(scored, key=lambda x: (x[0], x[1]))]

    def has_secret(self, host: Host) -> bool:
        return host.save_secret and self.keyring.lookup(host.id) is not None

    # -------------------------------------------------------------- recent
    def touch(self, host_id: str) -> None:
        rec = [r for r in self.state["recent"] if r[0] != host_id]
        rec.insert(0, [host_id, time.time()])
        self.state["recent"] = rec[:20]
        self.save_state()

    def recent(self, n: int = RECENT_MAX) -> list[tuple[Host, float]]:
        out = []
        for hid, ts in self.state["recent"]:
            h = self.get(hid)
            if h:
                out.append((h, ts))
            if len(out) >= n:
                break
        return out

    def clear_recent(self) -> None:
        self.state["recent"] = []
        self.save_state()

    # ---------------------------------------------------- captured / unsaved
    @staticmethod
    def endpoint(user: str, hostname: str, port: int) -> str:
        return f"{user}@{hostname}:{port}"

    def find_matching(self, user: str, hostname: str, port: int, alias: str = "") -> Host | None:
        for h in self.hosts:
            if h.port and int(h.port) != int(port):
                continue
            if h.user and user and h.user != user:
                continue
            if h.address in (hostname, alias):
                return h
        return None

    def capture(self, user: str, hostname: str, port: int, alias: str = "",
                proxyjump: str = "", identity: str = "") -> dict | None:
        """Record a host reached by a typed ssh. Returns the unsaved entry if new."""
        if self.find_matching(user, hostname, port, alias):
            return None
        key = self.endpoint(user, hostname, port)
        if key in self.state["ignore"]:
            return None
        for u in self.state["unsaved"]:
            if u["key"] == key:
                u["seen"] = time.time()
                self.save_state()
                return None
        entry = {"key": key, "user": user, "hostname": hostname, "port": port,
                 "alias": alias if alias != hostname else "", "proxyjump": proxyjump,
                 "identity": identity, "seen": time.time()}
        self.state["unsaved"].insert(0, entry)
        self.save_state()
        return entry

    def unsaved(self) -> list[dict]:
        return list(self.state["unsaved"])

    def save_unsaved(self, key: str) -> Host | None:
        u = next((x for x in self.state["unsaved"] if x["key"] == key), None)
        if not u:
            return None
        ident = u.get("identity", "")
        default_ids = {os.path.expanduser(f"~/.ssh/{n}") for n in
                       ("id_rsa", "id_ecdsa", "id_ecdsa_sk", "id_ed25519", "id_ed25519_sk", "id_xmss", "id_dsa")}
        h = Host(name=u.get("alias") or u["hostname"],
                 address=u.get("alias") or u["hostname"], user=u["user"], port=int(u["port"]),
                 auth="key" if ident and os.path.expanduser(ident) not in default_ids else "default",
                 identity=ident if ident and os.path.expanduser(ident) not in default_ids else "")
        if u.get("proxyjump"):
            j = next((x for x in self.hosts if x.address == u["proxyjump"] or
                      x.target_string() == u["proxyjump"]), None)
            if j:
                h.jump = j.id
        return self.upsert(h)

    def ignore(self, key: str) -> None:
        if key not in self.state["ignore"]:
            self.state["ignore"].append(key)
        self.state["unsaved"] = [u for u in self.state["unsaved"] if u["key"] != key]
        self.save_state()

    def dismiss_unsaved(self, key: str) -> None:
        self.state["unsaved"] = [u for u in self.state["unsaved"] if u["key"] != key]
        self.save_state()

    def _drop_unsaved_matching(self, host: Host) -> None:
        before = len(self.state["unsaved"])
        self.state["unsaved"] = [
            u for u in self.state["unsaved"]
            if not (host.address in (u["hostname"], u.get("alias")) and
                    int(host.port or 22) == int(u["port"]) and (not host.user or host.user == u["user"]))]
        if len(self.state["unsaved"]) != before:
            self.save_state()

    def _expire_unsaved(self) -> None:
        cutoff = time.time() - UNSAVED_DAYS * 86400
        self.state["unsaved"] = [u for u in self.state["unsaved"] if u.get("seen", 0) > cutoff]

    # -------------------------------------------------------- import/export
    def import_candidates(self) -> list[dict]:
        existing = {h.address for h in self.hosts}
        return [b for b in parse_ssh_config() if b["alias"] not in existing]

    def import_ssh_config(self, aliases: list[str]) -> list[Host]:
        added = []
        blocks = {b["alias"]: b for b in parse_ssh_config()}
        for a in aliases:
            b = blocks.get(a)
            if not b:
                continue
            # Address is the alias so every option in ~/.ssh/config still applies.
            h = Host(name=a, address=a, user="", port=22, group="")
            added.append(self.upsert(h))
        return added

    def export_toml(self, dest: Path) -> None:
        data = {"groups": self.groups,
                "host": [{**h.to_dict(), "save_secret": False} for h in self.hosts]}
        dest.write_text(tomlw.dumps(data))

    def import_toml(self, src: Path) -> int:
        with open(src, "rb") as f:
            data = tomllib.load(f)
        n = 0
        ids = {h.id for h in self.hosts}
        for d in data.get("host", []):
            if not d.get("address"):
                continue
            h = Host.from_dict({**d, "save_secret": False})
            if h.id in ids:
                h.id = uuid.uuid4().hex[:12]
            self.hosts.append(h)
            if h.group and h.group not in self.groups:
                self.groups.append(h.group)
            n += 1
        self.save()
        return n

    # ------------------------------------------------------ build commands
    def ssh_argv(self, host: Host, files_only: bool = False) -> list[str]:
        """argv after `ssh` that reaches the host (no remote command)."""
        argv: list[str] = []
        if host.port and int(host.port) != 22:
            argv += ["-p", str(host.port)]
        if host.auth == "key" and host.identity:
            argv += ["-i", os.path.expanduser(host.identity)]
        if host.auth == "password":
            argv += ["-o", "PreferredAuthentications=password,keyboard-interactive"]
        if host.jump:
            j = self.get(host.jump)
            if j:
                argv += ["-J", j.target_string()]
        argv.append(f"{host.user}@{host.address}" if host.user else host.address)
        return argv

    def remote_command(self, host: Host) -> list[str]:
        if not host.start_dir and not host.post_command:
            return []
        parts = []
        if host.start_dir:
            d = host.start_dir
            d = d if d.startswith("~") else shlex.quote(d)
            parts.append(f"cd {d}")
        if host.post_command:
            parts.append(host.post_command)
        parts.append('exec "$SHELL" -l')
        return ["-t", "; ".join(parts)]

    def shell_command(self, host: Host, askpass_program: str | None, ticket: str | None) -> str:
        """The line the tab's shell evaluates once (goes through the ssh wrapper)."""
        env = []
        if askpass_program and ticket:
            env = [f"SSH_ASKPASS={shlex.quote(askpass_program)}", "SSH_ASKPASS_REQUIRE=force",
                   f"TERMDECK_ASKPASS_TICKET={ticket}"]
        argv = self.ssh_argv(host)
        rc = self.remote_command(host)
        if rc:
            argv = argv[:-1] + [rc[0], argv[-1], rc[1]]
        return " ".join(env + ["ssh"] + [shlex.quote(a) for a in argv])

    def copy_command(self, host: Host) -> str:
        return "ssh " + " ".join(shlex.quote(a) for a in self.ssh_argv(host))
