"""CleanerEngine: scan, dry run, clean, log (PLAN 8.3).

Safety rules enforced here, independent of the rule classes:
 1. a path is touched only if its realpath lies inside a root of its rule
    (also resolved), so a symlink cannot point the engine elsewhere;
 2. hard block list: /, /home, $HOME, /etc, /usr, /var, /boot and their
    direct system children are never removed;
 3. every item is re-checked just before deletion: still exists, still
    owned by the user, still inside the root;
 4. root actions go through one `pkexec termdeck-helper` call carrying only
    fixed subcommands;
 5. every action is appended to ~/.local/state/termdeck/cleaner.log.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from termdeck import paths
from termdeck.cleaner.rules import COMMAND, DELETE, HELPER, TRASH, Item, Rule

WINDOWS = os.name == "nt"
UID = os.getuid() if hasattr(os, "getuid") else -1
HARD_BLOCK = {"/", "/home", "/root", "/etc", "/usr", "/var", "/boot", "/bin", "/sbin", "/lib",
              "/lib64", "/opt", "/srv", "/tmp", "/var/tmp", "/proc", "/sys", "/dev", "/run",
              "/snap", "/media", "/mnt"}


class Refused(Exception):
    pass


@dataclass
class GroupResult:
    rule_id: str
    name: str
    freed: int = 0
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _norm(path: str) -> str:
    return os.path.normcase(path).rstrip(os.sep) or os.sep


def _inside(path: str, root: str, allow_equal: bool) -> bool:
    path, root = _norm(path), _norm(root)
    if path == root:
        return allow_equal
    return path.startswith(root.rstrip(os.sep) + os.sep)


def windows_blocked() -> set[str]:
    """Folders the cleaner never removes on Windows, whatever a rule says."""
    env = os.environ
    home = str(Path.home())
    out = {home, os.path.dirname(home)}
    for var in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA",
                "LOCALAPPDATA", "PUBLIC", "OneDrive"):
        if env.get(var):
            out.add(env[var])
    for sub in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "AppData",
                ".ssh"):
        out.add(os.path.join(home, sub))
    return {_norm(os.path.realpath(p)) for p in out}


def is_blocked(real: str, home: str) -> bool:
    if WINDOWS:
        drive, rest = os.path.splitdrive(real)
        return rest.strip("\\/") == "" or _norm(real) in windows_blocked()
    return real in HARD_BLOCK or real == home or real.rstrip("/") == ""


def check_path(path: str, rule: Rule, contents_only: bool = False) -> str:
    """Return the resolved path if it may be touched under `rule`, else raise Refused."""
    if not path:
        raise Refused("không có đường dẫn")
    if not os.path.lexists(path):
        raise Refused("không còn tồn tại")
    real = os.path.realpath(path)
    home = os.path.realpath(str(Path.home()))
    if is_blocked(real, home):
        raise Refused(f"đường dẫn bị chặn cứng: {real}")
    roots = [os.path.realpath(str(r)) for r in rule.roots()]
    if not any(_inside(real, r, contents_only) for r in roots):
        raise Refused(f"nằm ngoài vùng cho phép của quy tắc: {real}")
    st = os.lstat(path)
    if not WINDOWS and st.st_uid != UID:
        raise Refused("không thuộc quyền của bạn")
    return real


def _writable(func, path, _exc) -> None:
    """rmtree hook: Windows refuses to delete read-only files (git objects, caches)."""
    import stat as _stat
    os.chmod(path, _stat.S_IWRITE)
    func(path)


def _remove(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        if WINDOWS:
            shutil.rmtree(path, onerror=_writable)
        else:
            shutil.rmtree(path)
    else:
        try:
            os.unlink(path)
        except PermissionError:
            if not WINDOWS:
                raise
            _writable(os.unlink, path, None)


def _trash(path: str) -> None:
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
    except (ImportError, ValueError):
        from send2trash import send2trash      # Windows recycle bin; also the web edition
        send2trash(path)
        return
    Gio.File.new_for_path(path).trash(None)


def helper_path() -> str:
    return str(paths.data_file("termdeck-helper"))


class CleanerEngine:
    def __init__(self, rules: list[Rule], log_path: Path | None = None):
        self.rules = {r.id: r for r in rules}
        self.order = [r.id for r in rules]
        self.log_path = log_path or paths.state_dir() / "cleaner.log"
        self.cancel = threading.Event()

    # ------------------------------------------------------------------ scan
    def scan(self, on_progress=None) -> dict[str, list[Item]]:
        self.cancel.clear()
        out: dict[str, list[Item]] = {}
        avail = [r for r in self.rules.values() if r.available()]
        for i, rule in enumerate(avail):
            if self.cancel.is_set():
                break
            if on_progress:
                on_progress(rule, i, len(avail))
            try:
                items = rule.scan()
            except Exception as e:  # a broken rule must not stop the others
                items = []
                self._log("scan-error", rule.id, "", 0, repr(e))
            if items:
                out[rule.id] = items
        return out

    # --------------------------------------------------------------- preview
    def preview(self, items: list[Item], limit: int = 2000) -> list[tuple[Item, list[str], str]]:
        """Dry run: for each item, the concrete paths that would go, or the reason it would not."""
        out = []
        for it in items:
            rule = self.rules[it.rule_id]
            if rule.method in (HELPER, COMMAND):
                cmd = " ".join(it.command) if it.command else "termdeck-helper " + " ".join(it.helper)
                out.append((it, [cmd], ""))
                continue
            try:
                check_path(it.path, rule, it.contents_only)
            except Refused as e:
                out.append((it, [], str(e)))
                continue
            if it.contents_only:
                try:
                    children = sorted(os.path.join(it.path, n) for n in os.listdir(it.path))
                except OSError as e:
                    out.append((it, [], str(e)))
                    continue
                out.append((it, children[:limit], ""))
            else:
                out.append((it, [it.path], ""))
        return out

    # ----------------------------------------------------------------- clean
    def clean(self, items: list[Item], dry_run: bool = False, on_progress=None,
              run_helper=None) -> list[GroupResult]:
        """Delete the selected items. `run_helper(subcommands)` is injectable for tests."""
        self.cancel.clear()
        results: dict[str, GroupResult] = {}
        by_rule: dict[str, list[Item]] = {}
        for it in items:
            by_rule.setdefault(it.rule_id, []).append(it)

        helper_jobs: list[tuple[Item, list[str]]] = []
        for rid in self.order:
            if rid not in by_rule:
                continue
            rule = self.rules[rid]
            res = results[rid] = GroupResult(rid, rule.name)
            for it in by_rule[rid]:
                if self.cancel.is_set():
                    res.skipped.append(it.label)
                    continue
                if it.disabled_reason:
                    res.skipped.append(f"{it.label}: {it.disabled_reason}")
                    continue
                if on_progress:
                    on_progress(rule, it)
                if rule.method == HELPER:
                    helper_jobs.append((it, it.helper))
                    continue
                if rule.method == COMMAND:
                    self._run_command(rule, it, res, dry_run)
                    continue
                self._clean_path(rule, it, res, dry_run)

        if helper_jobs and not self.cancel.is_set():
            self._run_helper(helper_jobs, results, dry_run, run_helper)
        for r in results.values():
            r.ok = not r.errors
        return [results[r] for r in self.order if r in results]

    def _clean_path(self, rule: Rule, it: Item, res: GroupResult, dry_run: bool) -> None:
        try:
            check_path(it.path, rule, it.contents_only)
        except Refused as e:
            res.errors.append(f"{it.path}: {e}")
            self._log("refused", rule.id, it.path, 0, str(e))
            return
        targets = []
        if it.contents_only:
            try:
                targets = [os.path.join(it.path, n) for n in os.listdir(it.path)]
            except OSError as e:
                res.errors.append(f"{it.path}: {e.strerror}")
                return
        else:
            targets = [it.path]
        for t in targets:
            if self.cancel.is_set():
                break
            try:
                check_path(t, rule, False)       # each child strictly inside the root
            except Refused as e:
                res.errors.append(f"{t}: {e}")
                self._log("refused", rule.id, t, 0, str(e))
                continue
            from termdeck.cleaner.rules import du
            size = du(t)
            if dry_run:
                res.freed += size
                continue
            try:
                if rule.method == TRASH:
                    _trash(t)
                elif rule.method == DELETE:
                    _remove(t)
                res.freed += size
                self._log(rule.method, rule.id, t, size, "ok")
            except Exception as e:
                msg = getattr(e, "strerror", None) or getattr(e, "message", None) or str(e)
                if WINDOWS and isinstance(e, PermissionError):
                    res.skipped.append(f"{t}: đang được chương trình khác dùng")
                    self._log(rule.method, rule.id, t, 0, "in use")
                    continue
                res.errors.append(f"{t}: {msg}")
                self._log(rule.method, rule.id, t, 0, f"error: {msg}")

    def _run_command(self, rule: Rule, it: Item, res: GroupResult, dry_run: bool) -> None:
        if dry_run:
            res.freed += it.size
            return
        try:
            r = subprocess.run(it.command, capture_output=True, text=True, timeout=600)
        except (OSError, subprocess.TimeoutExpired) as e:
            res.errors.append(f"{it.label}: {e}")
            return
        if r.returncode == 0:
            res.freed += it.size
            self._log("command", rule.id, " ".join(it.command), it.size, "ok")
        else:
            res.errors.append(f"{it.label}: {(r.stderr or r.stdout).strip()[:300]}")
            self._log("command", rule.id, " ".join(it.command), 0, "error")

    def _run_helper(self, jobs, results, dry_run, run_helper) -> None:
        subcommands: list[str] = []
        for _, args in jobs:
            subcommands += [";", *args] if subcommands else list(args)
        if dry_run:
            for it, _ in jobs:
                results[it.rule_id].freed += it.size
            return
        runner = run_helper or self._pkexec
        rc, out = runner(subcommands)
        status = {}
        for line in out.splitlines():
            # helper prints "<subcommand> ok" or "<subcommand> error <msg>"
            parts = line.split(" ", 2)
            if len(parts) >= 2:
                status[parts[0]] = (parts[1], parts[2] if len(parts) > 2 else "")
        for it, args in jobs:
            res = results[it.rule_id]
            st = status.get(args[0])
            if rc in (126, 127) and st is None:
                res.errors.append("Chưa nhập mật khẩu admin (đã huỷ).")
                self._log("helper", it.rule_id, args[0], 0, "cancelled")
            elif st and st[0] == "ok":
                res.freed += it.size
                self._log("helper", it.rule_id, " ".join(args), it.size, "ok")
            else:
                res.errors.append(f"{it.label}: {st[1] if st else out.strip()[:300]}")
                self._log("helper", it.rule_id, " ".join(args), 0, "error")

    @staticmethod
    def _pkexec(subcommands: list[str]) -> tuple[int, str]:
        try:
            r = subprocess.run(["pkexec", helper_path(), *subcommands], capture_output=True,
                               text=True, timeout=1800)
        except (OSError, subprocess.TimeoutExpired) as e:
            return 1, str(e)
        return r.returncode, r.stdout + r.stderr

    def _log(self, action: str, rule_id: str, target: str, size: int, result: str) -> None:
        try:
            paths.ensure(self.log_path.parent)
            with open(self.log_path, "a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{action}\t{rule_id}\t"
                        f"{target}\t{size}\t{result}\n")
        except OSError:
            pass
