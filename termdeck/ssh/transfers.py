"""TransferQueue (PLAN 10.5).

* at most N files at a time per host (each worker has its own SFTP channel)
* directories are expanded recursively, structure kept
* data goes to `<name>.termdeck-part` and is renamed when complete; size checked
* a partial file is resumed if the source size and mtime did not change
* conflicts are asked through a resolver callback (UI dialog B)
* cancel stops at once and deletes the part file
"""

from __future__ import annotations

import json
import os
import posixpath
import stat
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from termdeck import paths
from termdeck.ssh.sftp import SftpSession

UP, DOWN = "up", "down"
QUEUED, RUNNING, DONE, ERROR, CANCELLED, SKIPPED = (
    "queued", "running", "done", "error", "cancelled", "skipped")
PART = ".termdeck-part"
CHUNK = 256 * 1024

OVERWRITE, SKIP, BOTH, CANCEL_ALL = "overwrite", "skip", "both", "cancel_all"


@dataclass
class Job:
    direction: str
    local: str
    remote: str
    host_key: str
    host_label: str
    ssh_args: list[str]
    size: int = 0
    done_bytes: int = 0
    state: str = QUEUED
    error: str = ""
    speed: float = 0.0
    started: float = 0.0
    finished: float = 0.0
    parent: "Job | None" = field(default=None, repr=False)
    children: list["Job"] = field(default_factory=list, repr=False)
    is_dir: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    src_mtime: float = 0.0
    preserve_mode: bool = True
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def name(self) -> str:
        return os.path.basename(self.local if self.direction == UP else self.remote.rstrip("/"))

    @property
    def target(self) -> str:
        return self.remote if self.direction == UP else self.local

    @property
    def fraction(self) -> float:
        if self.is_dir:
            total = sum(c.size for c in self.children) or 1
            return sum(c.done_bytes for c in self.children) / total
        return self.done_bytes / self.size if self.size else (1.0 if self.state == DONE else 0.0)

    @property
    def eta(self) -> float | None:
        if self.speed <= 0:
            return None
        return max(0.0, (self.size - self.done_bytes) / self.speed)

    @property
    def active(self) -> bool:
        return self.state in (QUEUED, RUNNING)

    def cancel(self) -> None:
        self._cancel.set()
        for c in self.children:
            c.cancel()


class Cancelled(Exception):
    pass


class TransferQueue:
    def __init__(self, bus=None, parallel: int = 2, resolver: Callable | None = None,
                 resume_path=None, session_factory=None):
        self.bus = bus
        # (ssh_args, host_key) -> opened SftpSession; the web edition plugs paramiko in here
        self.session_factory = session_factory
        self.parallel = parallel
        self.resolver = resolver           # (job, local_info, remote_info) -> decision, apply_all
        self.jobs: list[Job] = []          # top-level jobs, in order
        self._pending: list[Job] = []      # file jobs waiting
        self._running: dict[str, int] = {}
        self._lock = threading.Lock()
        self._cv = threading.Condition(self._lock)
        self._sticky: dict[str, str] = {}  # batch id -> decision for "apply to all"
        self._cancel_all = threading.Event()
        self._sessions: dict[str, list[SftpSession]] = {}
        self.resume_path = resume_path or paths.state_dir() / "transfers.json"
        self._resume = self._load_resume()
        self._dispatcher = threading.Thread(target=self._dispatch_loop, daemon=True, name="xfer")
        self._dispatcher.start()

    # ------------------------------------------------------------ public api
    def upload(self, local_paths: list[str], remote_dir: str, ssh_args: list[str],
               host_key: str, host_label: str) -> list[Job]:
        out = []
        for lp in local_paths:
            lp = os.path.abspath(lp)
            remote = posixpath.join(remote_dir, os.path.basename(lp.rstrip("/")))
            job = Job(UP, lp, remote, host_key, host_label, ssh_args)
            if os.path.isdir(lp) and not os.path.islink(lp):
                job.is_dir = True
                for root, dirs, files in os.walk(lp):
                    dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
                    rel = os.path.relpath(root, lp)
                    rdir = remote if rel == "." else posixpath.join(remote, *rel.split(os.sep))
                    for f in files:
                        p = os.path.join(root, f)
                        if os.path.islink(p) or not os.path.isfile(p):
                            continue
                        st = os.stat(p)
                        c = Job(UP, p, posixpath.join(rdir, f), host_key, host_label, ssh_args,
                                size=st.st_size, src_mtime=st.st_mtime, parent=job)
                        job.children.append(c)
                job.size = sum(c.size for c in job.children)
            else:
                st = os.stat(lp)
                job.size, job.src_mtime = st.st_size, st.st_mtime
            out.append(job)
        self._enqueue(out)
        return out

    def download(self, remote_paths: list[tuple[str, bool, int, float]], local_dir: str,
                 ssh_args: list[str], host_key: str, host_label: str,
                 lister: SftpSession | None = None) -> list[Job]:
        """remote_paths: (path, is_dir, size, mtime)."""
        out = []
        for rp, is_dir, size, mtime in remote_paths:
            local = os.path.join(local_dir, posixpath.basename(rp.rstrip("/")))
            job = Job(DOWN, local, rp, host_key, host_label, ssh_args, size=size, src_mtime=mtime)
            if is_dir:
                job.is_dir = True
                job.size = 0
                if lister is not None:
                    for path, sz, mt in lister.walk_files(rp):
                        rel = posixpath.relpath(path, rp)
                        c = Job(DOWN, os.path.join(local, *rel.split("/")), path, host_key,
                                host_label, ssh_args, size=sz, src_mtime=mt, parent=job)
                        job.children.append(c)
                    job.size = sum(c.size for c in job.children)
            out.append(job)
        self._enqueue(out)
        return out

    def cancel(self, job: Job) -> None:
        job.cancel()
        with self._cv:
            for j in [job, *job.children]:
                if j.state == QUEUED:
                    j.state = CANCELLED
                    if j in self._pending:
                        self._pending.remove(j)
            self._cv.notify_all()
        self._publish(job)

    def clear_finished(self) -> None:
        with self._lock:
            self.jobs = [j for j in self.jobs if j.active]
        self._publish(None)

    def active_count(self) -> int:
        return sum(1 for j in self.jobs if j.active)

    def totals(self) -> tuple[int, int, int]:
        """(bytes done, bytes total, files left) over active top-level jobs."""
        act = [j for j in self.jobs if j.active]
        done = sum(int(j.fraction * j.size) for j in act)
        total = sum(j.size for j in act)
        left = sum(len([c for c in j.children if c.active]) if j.is_dir else 1 for j in act)
        return done, total, left

    # ------------------------------------------------------------ internals
    def _enqueue(self, jobs: list[Job]) -> None:
        with self._cv:
            for j in jobs:
                self.jobs.append(j)
                if j.is_dir:
                    if not j.children:
                        j.state = DONE if j.direction == UP else QUEUED
                        if j.direction == DOWN:
                            self._pending.append(j)     # empty dir: just create it
                    else:
                        j.state = QUEUED
                        self._pending.extend(j.children)
                else:
                    self._pending.append(j)
            self._cv.notify_all()
        for j in jobs:
            self._publish(j)

    def _dispatch_loop(self) -> None:
        while True:
            with self._cv:
                job = None
                while job is None:
                    for j in self._pending:
                        if self._running.get(j.host_key, 0) < self.parallel:
                            job = j
                            break
                    if job is None:
                        self._cv.wait()
                self._pending.remove(job)
                self._running[job.host_key] = self._running.get(job.host_key, 0) + 1
            threading.Thread(target=self._worker, args=(job,), daemon=True).start()

    def _session(self, job: Job) -> SftpSession:
        with self._lock:
            pool = self._sessions.setdefault(job.host_key, [])
            while pool:
                s = pool.pop()
                if s.alive:
                    return s
        if self.session_factory is not None:
            return self.session_factory(job.ssh_args, job.host_key)
        return SftpSession(job.ssh_args).open()

    def _release(self, job: Job, s: SftpSession) -> None:
        with self._lock:
            if s.alive:
                self._sessions.setdefault(job.host_key, []).append(s)

    def _worker(self, job: Job) -> None:
        top = job.parent or job
        s = None
        try:
            if job._cancel.is_set():
                raise Cancelled()
            job.state = RUNNING
            job.started = time.time()
            if top.state == QUEUED:
                top.state = RUNNING
                top.started = job.started
            self._publish(top)
            s = self._session(job)
            if job.is_dir:                       # empty remote dir download
                os.makedirs(job.local, exist_ok=True)
            elif job.direction == UP:
                self._upload(s, job)
            else:
                self._download(s, job)
            if job.state == RUNNING:
                job.state = DONE
        except Cancelled:
            job.state = CANCELLED
        except Exception as e:
            job.state = ERROR
            job.error = getattr(e, "strerror", None) or str(e) or e.__class__.__name__
            if s is not None and not s.alive:
                s = None
        finally:
            job.finished = time.time()
            if s is not None:
                self._release(job, s)
            with self._cv:
                self._running[job.host_key] -= 1
                self._cv.notify_all()
            if job.parent is not None:
                self._update_parent(job.parent)
            self._publish(top)

    def _update_parent(self, p: Job) -> None:
        states = {c.state for c in p.children}
        if states & {QUEUED, RUNNING}:
            return
        if ERROR in states:
            p.state = ERROR
            errs = [c for c in p.children if c.state == ERROR]
            p.error = f"{len(errs)} file lỗi: {errs[0].error}"
        elif states <= {CANCELLED}:
            p.state = CANCELLED
        else:
            p.state = DONE
        p.finished = time.time()

    # --- conflict handling
    def _resolve(self, job: Job, exists_info) -> str:
        top = job.parent or job
        if top.id in self._sticky:
            return self._sticky[top.id]
        if self.resolver is None:
            return OVERWRITE
        decision, apply_all = self.resolver(job, exists_info)
        if apply_all or decision == CANCEL_ALL:
            self._sticky[top.id] = decision
        if decision == CANCEL_ALL:
            top.cancel()
        return decision

    @staticmethod
    def _both_name(path: str, exists, sep=os.path) -> str:
        base, ext = sep.splitext(path)
        n = 1
        while True:
            cand = f"{base} ({n}){ext}"
            if not exists(cand):
                return cand
            n += 1

    # --- resume bookkeeping
    def _load_resume(self) -> dict:
        try:
            return json.loads(self.resume_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save_resume(self) -> None:
        try:
            paths.ensure(self.resume_path.parent)
            self.resume_path.write_text(json.dumps(self._resume))
        except OSError:
            pass

    def _resume_key(self, job: Job) -> str:
        return f"{job.direction}|{job.host_key}|{job.local}|{job.remote}"

    def _resume_offset(self, job: Job, part_size: int | None) -> int:
        if not part_size:
            return 0
        rec = self._resume.get(self._resume_key(job))
        if rec and rec[0] == job.size and abs(rec[1] - job.src_mtime) < 1 and part_size <= job.size:
            return part_size
        return 0

    def _mark_resume(self, job: Job, on: bool) -> None:
        k = self._resume_key(job)
        if on:
            self._resume[k] = [job.size, job.src_mtime]
        else:
            self._resume.pop(k, None)
        self._save_resume()

    # --- copy loops
    def _progress(self, job: Job, t0: float, start_bytes: int) -> None:
        dt = time.time() - t0
        if dt > 0.2:
            job.speed = (job.done_bytes - start_bytes) / dt

    def _upload(self, s: SftpSession, job: Job) -> None:
        remote = job.remote
        if s.exists(remote):
            st = s.stat(remote)
            decision = self._resolve(job, (os.stat(job.local), st))
            if decision == SKIP:
                job.state = SKIPPED
                return
            if decision == CANCEL_ALL:
                raise Cancelled()
            if decision == BOTH:
                remote = self._both_name(remote, s.exists, posixpath)
                job.remote = remote
        s.makedirs(posixpath.dirname(remote))
        part = remote + PART
        try:
            part_size = s.stat(part).st_size
        except OSError:
            part_size = None
        offset = self._resume_offset(job, part_size)
        self._mark_resume(job, True)
        job.done_bytes = offset
        t0, last = time.time(), 0.0
        with open(job.local, "rb") as src, s.sftp.open(part, "ab" if offset else "wb") as dst:
            dst.set_pipelined(True)
            src.seek(offset)
            while True:
                if job._cancel.is_set() or self._cancel_all.is_set():
                    dst.close()
                    try:
                        s.sftp.remove(part)
                    except OSError:
                        pass
                    self._mark_resume(job, False)
                    raise Cancelled()
                buf = src.read(CHUNK)
                if not buf:
                    break
                dst.write(buf)
                job.done_bytes += len(buf)
                self._progress(job, t0, offset)
                if time.time() - last > 0.25:
                    last = time.time()
                    self._publish(job.parent or job)
        got = s.stat(part).st_size
        if got != job.size:
            raise IOError(f"Kích thước không khớp sau khi tải lên ({got} ≠ {job.size}).")
        if s.exists(remote):
            s.remove(remote)
        s.rename(part, remote)
        try:
            st = os.stat(job.local)
            s.sftp.utime(remote, (st.st_atime, st.st_mtime))
            if job.preserve_mode:
                s.chmod(remote, stat.S_IMODE(st.st_mode))
        except OSError:
            pass
        self._mark_resume(job, False)

    def _download(self, s: SftpSession, job: Job) -> None:
        local = job.local
        if os.path.exists(local):
            decision = self._resolve(job, (os.stat(local), s.stat(job.remote)))
            if decision == SKIP:
                job.state = SKIPPED
                return
            if decision == CANCEL_ALL:
                raise Cancelled()
            if decision == BOTH:
                local = self._both_name(local, os.path.exists)
                job.local = local
        if not job.size:
            st = s.stat(job.remote)
            job.size, job.src_mtime = st.st_size or 0, st.st_mtime or 0
        os.makedirs(os.path.dirname(local) or ".", exist_ok=True)
        part = local + PART
        part_size = os.path.getsize(part) if os.path.exists(part) else None
        offset = self._resume_offset(job, part_size)
        self._mark_resume(job, True)
        job.done_bytes = offset
        t0, last = time.time(), 0.0
        with s.sftp.open(job.remote, "rb") as src, open(part, "ab" if offset else "wb") as dst:
            if offset:
                src.seek(offset)
            src.prefetch(job.size)
            while True:
                if job._cancel.is_set() or self._cancel_all.is_set():
                    dst.close()
                    try:
                        os.unlink(part)
                    except OSError:
                        pass
                    self._mark_resume(job, False)
                    raise Cancelled()
                buf = src.read(CHUNK)
                if not buf:
                    break
                dst.write(buf)
                job.done_bytes += len(buf)
                self._progress(job, t0, offset)
                if time.time() - last > 0.25:
                    last = time.time()
                    self._publish(job.parent or job)
        got = os.path.getsize(part)
        if got != job.size:
            raise IOError(f"Kích thước không khớp sau khi tải về ({got} ≠ {job.size}).")
        os.replace(part, local)
        try:
            os.utime(local, (job.src_mtime, job.src_mtime))
        except OSError:
            pass
        self._mark_resume(job, False)

    def _publish(self, job: Job | None) -> None:
        if self.bus is not None:
            self.bus.publish("transfer", job)
