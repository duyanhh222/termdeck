"""Confirmation dialogs (PLAN 11). Destructive buttons are red and never the default;
Esc always cancels."""

from __future__ import annotations

import os
import signal
import threading
import time
from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from termdeck.events import human_size  # noqa: E402
from termdeck.ui.widgets import label  # noqa: E402


def alert(parent, heading: str, body: str = "", responses: list[tuple[str, str, str]] | None = None,
          on_response: Callable[[str], None] | None = None, extra: Gtk.Widget | None = None,
          default: str = "cancel") -> Adw.AlertDialog:
    """responses: [(id, label, appearance)] with appearance '', 'suggested' or 'destructive'."""
    d = Adw.AlertDialog(heading=heading, body=body)
    d.set_body_use_markup(False)
    for rid, text, app in responses or [("ok", "OK", "")]:
        d.add_response(rid, text)
        if app == "destructive":
            d.set_response_appearance(rid, Adw.ResponseAppearance.DESTRUCTIVE)
        elif app == "suggested":
            d.set_response_appearance(rid, Adw.ResponseAppearance.SUGGESTED)
    ids = [r[0] for r in responses or [("ok", "", "")]]
    d.set_close_response("cancel" if "cancel" in ids else ids[0])
    d.set_default_response(default if default in ids else ids[0])
    if extra is not None:
        d.set_extra_child(extra)
    if on_response:
        d.connect("response", lambda _d, r: on_response(r))
    d.present(parent)
    return d


def confirm(parent, heading, body, ok_label, on_ok: Callable[[], None], destructive=True,
            cancel_label="Huỷ"):
    alert(parent, heading, body,
          [("cancel", cancel_label, ""), ("ok", ok_label, "destructive" if destructive else "suggested")],
          lambda r: on_ok() if r == "ok" else None)


def confirm_paste(parent, text: str, on_ok):
    view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    view.get_buffer().set_text(text[:4000])
    sc = Gtk.ScrolledWindow(child=view, min_content_height=120, max_content_height=260,
                            propagate_natural_height=True)
    n = text.rstrip("\n").count("\n") + 1
    alert(parent, "Dán nhiều dòng?", f"Nội dung có {n} dòng; mỗi dòng có thể chạy như một lệnh.",
          [("cancel", "Huỷ", ""), ("ok", "Dán", "suggested")],
          lambda r: on_ok() if r == "ok" else None, extra=sc)


def confirm_clean(parent, groups: list[tuple[str, int, str, bool]], on_ok):
    """Dialog A. groups: (name, size, method label, admin)."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    total = 0
    admin = False
    for name, size, method, is_admin in groups:
        row = Gtk.Box(spacing=8)
        row.append(label(name, xalign=0, ellipsize=True))
        row.get_first_child().set_hexpand(True)
        row.append(label(method, "dim", "small"))
        row.append(label(human_size(size), "numeric"))
        box.append(row)
        total += size
        admin = admin or is_admin
    note = "Bạn sẽ được hỏi mật khẩu admin một lần cho các nhóm cần quyền admin." if admin else ""
    alert(parent, f"Dọn {human_size(total)}?",
          "Các mục \"Xoá hẳn\" không khôi phục được. " + note,
          [("cancel", "Huỷ", ""), ("ok", "Dọn", "destructive")],
          lambda r: on_ok() if r == "ok" else None, extra=box)


# ---------------------------------------------------------------- dialog B

class ConflictAsker:
    """Called from transfer worker threads; shows dialog B on the UI thread and blocks."""

    def __init__(self, window):
        self.window = window
        self.lock = threading.Lock()

    def __call__(self, job, info):
        with self.lock:                       # one dialog at a time
            ev = threading.Event()
            result = {"d": "skip", "all": False}
            GLib.idle_add(self._show, job, info, ev, result)
            ev.wait()
            return result["d"], result["all"]

    def _show(self, job, info, ev, result):
        local_st, remote_st = info
        up = job.direction == "up"
        src_t, dst_t = (local_st.st_mtime, remote_st.st_mtime) if up else (remote_st.st_mtime, local_st.st_mtime)
        src_s, dst_s = (local_st.st_size, remote_st.st_size) if up else (remote_st.st_size, local_st.st_size)

        def fmt(t):
            return time.strftime("%d/%m/%Y %H:%M", time.localtime(t or 0))
        grid = Gtk.Grid(column_spacing=12, row_spacing=4)
        grid.attach(label("", "dim"), 0, 0, 1, 1)
        grid.attach(label("Đang có" + (" (trên server)" if up else " (trên máy)"), "heading"), 1, 0, 1, 1)
        grid.attach(label("File mới" + (" (từ máy)" if up else " (từ server)"), "heading"), 2, 0, 1, 1)
        grid.attach(label("Kích thước", "dim"), 0, 1, 1, 1)
        grid.attach(label(human_size(dst_s)), 1, 1, 1, 1)
        grid.attach(label(human_size(src_s)), 2, 1, 1, 1)
        grid.attach(label("Sửa lúc", "dim"), 0, 2, 1, 1)
        newer_dst = (dst_t or 0) > (src_t or 0)
        grid.attach(label(fmt(dst_t) + ("  ← mới hơn" if newer_dst else "")), 1, 2, 1, 1)
        grid.attach(label(fmt(src_t) + ("" if newer_dst else "  ← mới hơn")), 2, 2, 1, 1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.append(grid)
        top = job.parent or job
        remaining = len([c for c in top.children if c.state == "queued"]) if top.children else 0
        check = Gtk.CheckButton(label=f"Áp dụng cho {remaining} file còn lại")
        if remaining:
            box.append(check)

        def done(r):
            result["d"] = {"overwrite": "overwrite", "skip": "skip", "both": "both",
                           "cancel": "cancel_all"}.get(r, "skip")
            result["all"] = check.get_active()
            ev.set()
        alert(self.window, f"\"{job.name}\" đã tồn tại", "", [
            ("cancel", "Huỷ tất cả", ""), ("skip", "Bỏ qua", ""), ("both", "Giữ cả hai", ""),
            ("overwrite", "Ghi đè", "destructive")], done, extra=box, default="skip")
        return False


# ---------------------------------------------------------------- dialog C + kill flow

def _alive(pid: int, create_time: float | None = None) -> bool:
    try:
        import psutil
        p = psutil.Process(pid)
        if create_time and abs(p.create_time() - create_time) > 1:
            return False
        return p.status() != psutil.STATUS_ZOMBIE
    except Exception:
        return False


def _signal(procs: list, sig: int) -> tuple[list, list]:
    """Send `sig` as the current user. Returns (procs needing admin, [(proc, error)])."""
    need_admin, failed = [], []
    for p in procs:
        try:
            os.kill(p.pid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:
            need_admin.append(p)
        except OSError as e:
            failed.append((p, e.strerror))
    return need_admin, failed


def admin_signal(window, procs: list, sig: int, on_result: Callable[[bool], None]) -> None:
    """Send `sig` to other users' processes through pkexec (password popup, like sudo).

    Runs `pkexec kill` in a thread so the window stays responsive while the
    password dialog is open; on_result(ok) is called back on the main loop.
    """
    import subprocess
    import threading
    # a PID may have been reused since the list was sampled: only signal ones that still match
    pids = [str(p.pid) for p in procs if _alive(p.pid, getattr(p, "create_time", None))]
    if not pids:
        on_result(True)
        return

    def work():
        try:
            r = subprocess.run(["pkexec", "/usr/bin/kill", f"-{signal.Signals(sig).name}", "--", *pids],
                               capture_output=True, text=True, timeout=300)
            rc, err = r.returncode, r.stderr.strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            rc, err = 1, str(e)

        def done():
            if rc in (126, 127):
                window.toast("Chưa nhập mật khẩu admin (đã huỷ).")
            elif rc != 0:
                window.toast(f"Không gửi được tín hiệu: {err.splitlines()[-1] if err else 'lỗi không rõ'}")
            on_result(rc == 0)
            return False
        GLib.idle_add(done)
    threading.Thread(target=work, daemon=True).start()


def terminate(window, procs: list, name: str, on_done: Callable[[], None] | None = None,
              wait: float = 5.0) -> None:
    """SIGTERM, wait 5 s, then dialog C (wait 10 s more / leave / SIGKILL).
    procs: ProcInfo-like objects with pid and create_time. Processes of other
    users are signalled through pkexec, which asks for the admin password."""

    def check():
        alive = [p for p in procs if _alive(p.pid, p.create_time)]
        if not alive:
            window.toast(f"Đã kết thúc {name}")
            if on_done:
                on_done()
            return False

        def resp(r):
            if r == "wait":
                GLib.timeout_add(10000, check)
            elif r == "kill":
                def after(ok=True):
                    if ok:
                        GLib.timeout_add(500, lambda: (window.toast(f"Đã buộc dừng {name}"),
                                                       on_done() if on_done else None, False)[2])
                need_admin, _failed = _signal(alive, signal.SIGKILL)
                if need_admin:
                    admin_signal(window, need_admin, signal.SIGKILL, after)
                else:
                    after()
        alert(window, f"{name} chưa thoát",
              f"Đã gửi yêu cầu kết thúc (SIGTERM) {int(wait)} giây trước nhưng tiến trình vẫn chạy. "
              "Buộc dừng (SIGKILL) sẽ dừng ngay, dữ liệu chưa lưu của nó sẽ mất.",
              [("cancel", "Để yên", ""), ("wait", "Chờ thêm 10 giây", ""),
               ("kill", "Buộc dừng", "destructive")], resp)
        return False

    def start_wait(ok=True):
        # after a cancelled password prompt, only wait if some signals did go out
        if ok or len(need_admin) < len(procs):
            GLib.timeout_add(int(wait * 1000), check)

    need_admin, _failed = _signal(procs, signal.SIGTERM)
    if need_admin:
        admin_signal(window, need_admin, signal.SIGTERM, start_wait)
    else:
        start_wait()


def send_signal(window, procs: list, sig: int, name: str,
                on_done: Callable[[], None] | None = None) -> None:
    need_admin, failed = _signal(procs, sig)
    if failed:
        p, err = failed[0]
        window.toast(f"Không gửi được tín hiệu tới PID {p.pid}: {err}")
        return

    def finish(ok=True):
        if ok and on_done:
            on_done()
    if need_admin:
        admin_signal(window, need_admin, sig, finish)
    else:
        finish()
