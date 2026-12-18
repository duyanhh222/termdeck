"""Panel Files: remote browser over the tab's SSH connection (PLAN 10.3-10.5)."""

from __future__ import annotations

import os
import posixpath
import shlex
import subprocess
import tempfile
import threading
import time

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from termdeck.events import human_duration, human_size
from termdeck.ssh.sftp import RemoteEntry, SftpError, SftpSession
from termdeck.ssh.transfers import (CANCELLED, DONE, ERROR, RUNNING, SKIPPED, UP, Job)
from termdeck.ui import dialogs
from termdeck.ui.widgets import (Column, TreeTable, clear_children, dot, label, level_bar,
                                 popover_menu, right_click, set_level, sync_store)

DRAG_LIMIT = 20 * 1024 * 1024
EDIT_LIMIT = 20 * 1024 * 1024

def remote_cwd_script(pane_id: str) -> str:
    """Shell snippet run over the shared connection: print the directory of the
    interactive shell that belongs to `pane_id`.

    Every session of one connection is a child of the same sshd process. The
    pane's shell is found by LC_TERMDECK_PANE in its environment (sent by the
    ssh wrapper). If the server dropped that variable, answer only when there is
    exactly one interactive shell, so another tab's directory is never shown."""
    pid = "".join(ch for ch in pane_id if ch in "0123456789abcdef")
    return ("exec sh -c 'n=0; one=; "
            "for c in $(cat /proc/$PPID/task/*/children 2>/dev/null); do "
            "[ \"$c\" = \"$$\" ] && continue; "
            "case \"$(readlink /proc/$c/fd/0 2>/dev/null)\" in /dev/pts/*) ;; *) continue;; esac; "
            f"if tr \"\\000\" \"\\n\" < /proc/$c/environ 2>/dev/null | grep -qx LC_TERMDECK_PANE={pid}; "
            "then readlink /proc/$c/cwd; exit 0; fi; "
            "n=$((n+1)); one=$(readlink /proc/$c/cwd); done; "
            "[ \"$n\" = 1 ] && echo \"$one\"'")


class Conn:
    """One SFTP browsing session for an SSH endpoint."""

    def __init__(self, key: str, label: str, ssh_args: list[str], socket: str, info: dict):
        self.key, self.label, self.ssh_args, self.socket = key, label, ssh_args, socket
        self.info = info
        self.session: SftpSession | None = None
        self.cwd: str | None = None
        self.state = "connecting"          # connecting | ok | lost
        self.error = ""
        self.last_terminal_dir: str | None = None
        self.follow_ok = True


class FilesPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.window = window
        self.app = window.app
        self.config = window.app.config
        for m in ("start", "end"):
            getattr(self, f"set_margin_{m}")(10)
        self.set_margin_bottom(8)
        self.conns: dict[str, Conn] = {}
        self.conn: Conn | None = None
        self.pane = None
        self.show_hidden = False
        self.editing: dict[str, tuple] = {}

        self.stack = Gtk.Stack(vexpand=True)
        self.append(self.stack)

        # ---- not connected page
        st = Adw.StatusPage(icon_name="network-server-symbolic", title="Tab này không SSH",
                            description="Gõ ssh &lt;host&gt; trong terminal, hoặc bấm một host trong thanh "
                                        "Hosts (F8). Panel Files sẽ tự kết nối, không hỏi lại mật khẩu.")
        btn = Gtk.Button(label="Kết nối tới host…", halign=Gtk.Align.CENTER)
        btn.add_css_class("pill")
        btn.connect("clicked", lambda *_: self.manual_connect_dialog())
        st.set_child(btn)
        self.stack.add_named(st, "none")

        # ---- browser page
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.stack.add_named(page, "browser")

        # 1. connection line: which server, which tab it follows
        card = Gtk.Box(spacing=8)
        card.add_css_class("card")
        card.add_css_class("card-pad")
        self.conn_dot = dot()
        self.conn_dot.set_valign(Gtk.Align.CENTER)
        card.append(self.conn_dot)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.conn_title = label("", "heading", ellipsize=True)
        self.conn_sub = label("", "dim-label", "caption", ellipsize=True)
        col.append(self.conn_title)
        col.append(self.conn_sub)
        card.append(col)
        self.follow_btn = Gtk.ToggleButton(active=self.config.get("ssh", "follow_terminal"),
                                           valign=Gtk.Align.CENTER,
                                           tooltip_text="Tự đi tới thư mục đang đứng trong terminal của tab")
        fb = Gtk.Box(spacing=6)
        fb.append(Gtk.Image(icon_name="utilities-terminal-symbolic"))
        fb.append(Gtk.Label(label="Theo terminal"))
        self.follow_btn.set_child(fb)
        card.append(self.follow_btn)
        self.disc_btn = Gtk.Button(label="Ngắt", valign=Gtk.Align.CENTER, css_classes=["flat"])
        self.disc_btn.connect("clicked", lambda *_: self._disconnect_or_reconnect())
        card.append(self.disc_btn)
        page.append(card)

        # 2. where: up / refresh + clickable path (pencil to type a path)
        nav = Gtk.Box(spacing=4)
        for icon, tip, cb in (("go-up-symbolic", "Lên một cấp (Backspace)", self.go_up),
                              ("go-home-symbolic", "Về thư mục home", self.go_home),
                              ("view-refresh-symbolic", "Làm mới (F5)", self.refresh)):
            b = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["flat"])
            b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
            b.connect("clicked", lambda *_a, cb=cb: cb())
            nav.append(b)
        self.crumbs = Gtk.Box()
        crumb_sc = Gtk.ScrolledWindow(child=self.crumbs, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                      hexpand=True, propagate_natural_height=True)
        self.path_entry = Gtk.Entry(hexpand=True, placeholder_text="/đường/dẫn trên server")
        self.path_entry.connect("activate", lambda e: (self.navigate(e.get_text().strip()),
                                                       self.path_stack.set_visible_child_name("crumbs")))
        esc = Gtk.EventControllerKey()
        esc.connect("key-pressed", lambda _c, k, *_: k == Gdk.KEY_Escape and
                    (self.path_stack.set_visible_child_name("crumbs") or True))
        self.path_entry.add_controller(esc)
        self.path_stack = Gtk.Stack(hexpand=True)
        self.path_stack.add_named(crumb_sc, "crumbs")
        self.path_stack.add_named(self.path_entry, "entry")
        nav.append(self.path_stack)
        edit = Gtk.Button(icon_name="document-edit-symbolic", tooltip_text="Gõ đường dẫn (Ctrl+L)",
                          css_classes=["flat"])
        edit.connect("clicked", lambda *_: self._edit_path())
        nav.append(edit)
        page.append(nav)

        # 3. actions
        acts = Gtk.Box(spacing=6)
        up = Adw.SplitButton(tooltip_text="Chọn file trên máy để tải lên thư mục này")
        up.set_child(Adw.ButtonContent(icon_name="go-up-symbolic", label="Tải lên"))
        up.connect("clicked", lambda *_: self.pick_upload(False))
        up_menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        b = Gtk.Button(label="Tải lên cả thư mục…", css_classes=["flat"])
        b.get_child().set_xalign(0)
        b.connect("clicked", lambda *_: (up.get_popover().popdown(), self.pick_upload(True)))
        up_menu.append(b)
        up.set_popover(Gtk.Popover(child=up_menu))
        acts.append(up)
        self.down_btn = Adw.SplitButton(tooltip_text="Tải các mục đang chọn về thư mục Tải về")
        self.down_btn.set_child(Adw.ButtonContent(icon_name="go-down-symbolic", label="Tải về"))
        self.down_btn.connect("clicked", lambda *_: self.download_selected(None))
        dm = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        b2 = Gtk.Button(label="Tải về thư mục khác…", css_classes=["flat"])
        b2.get_child().set_xalign(0)
        b2.connect("clicked", lambda *_: (self.down_btn.get_popover().popdown(), self.download_to()))
        dm.append(b2)
        self.down_btn.set_popover(Gtk.Popover(child=dm))
        acts.append(self.down_btn)
        acts.append(Gtk.Box(hexpand=True))
        nb = Gtk.Button(icon_name="folder-new-symbolic", tooltip_text="Thư mục mới", css_classes=["flat"])
        nb.update_property([Gtk.AccessibleProperty.LABEL], ["Thư mục mới"])
        nb.connect("clicked", lambda *_: self.new_folder())
        acts.append(nb)
        hid = Gtk.ToggleButton(icon_name="view-reveal-symbolic", tooltip_text="Hiện file ẩn",
                               css_classes=["flat"])
        hid.update_property([Gtk.AccessibleProperty.LABEL], ["Hiện file ẩn"])
        hid.connect("toggled", lambda b: (setattr(self, "show_hidden", b.get_active()), self.refresh()))
        acts.append(hid)
        page.append(acts)

        self.table = TreeTable([
            Column("Tên", self._r_name, self._mk_name, expand=True,
                   sort_key=lambda e: (not e.is_dir, e.name.lower()), id="name"),
            Column("Kích thước", lambda lb, r: lb.set_label("" if r.data.is_dir else human_size(r.data.size)),
                   width=84, xalign=1, sort_key=lambda e: (not e.is_dir, e.size), id="size"),
            Column("Sửa lúc", lambda lb, r: lb.set_label(time.strftime("%d/%m/%y %H:%M", time.localtime(r.data.mtime))),
                   width=110, sort_key=lambda e: (not e.is_dir, e.mtime), id="mtime"),
            Column("Quyền", lambda lb, r: lb.set_label(r.data.perms), width=90, visible=False,
                   sort_key=lambda e: e.mode, id="perms"),
            Column("Chủ sở hữu", lambda lb, r: lb.set_label(f"{r.data.uid}:{r.data.gid}"), width=80,
                   visible=False, sort_key=lambda e: e.uid, id="owner"),
        ], multi=True)
        self.table.sort_by("name", False)
        self.table.view.connect("activate", self._on_activate)
        self.table.selection.connect("selection-changed", lambda *_: self._update_buttons())
        right_click(self.table.view, self._context)
        self._header_menu()
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.table.view.add_controller(keys)
        self._setup_dnd()
        self.list_overlay = Gtk.Overlay(child=Gtk.Frame(child=self.table))
        self.drop_hint = label("", "drop-overlay")
        self.drop_hint.set_halign(Gtk.Align.CENTER)
        self.drop_hint.set_valign(Gtk.Align.END)
        self.drop_hint.set_margin_bottom(14)
        self.drop_hint.set_visible(False)
        self.drop_hint.set_can_target(False)
        self.list_overlay.add_overlay(self.drop_hint)
        self.empty_hint = Adw.StatusPage(icon_name="folder-symbolic", title="Thư mục trống",
                                         description="Kéo file từ máy vào đây để tải lên.")
        self.empty_hint.add_css_class("compact")
        self.empty_hint.set_can_target(False)
        self.empty_hint.set_visible(False)
        self.list_overlay.add_overlay(self.empty_hint)
        page.append(self.list_overlay)

        self.error_box = Gtk.Box(spacing=8)
        self.error_box.add_css_class("error-row")
        self.error_label = label("", "small", wrap=True)
        self.error_label.set_hexpand(True)
        self.error_box.append(self.error_label)
        retry = Gtk.Button(label="Thử lại", valign=Gtk.Align.CENTER)
        retry.connect("clicked", lambda *_: self._retry())
        self.error_box.append(retry)
        self.error_box.set_visible(False)
        page.append(self.error_box)

        # ---- transfer queue (always visible at the bottom)
        qhead = Gtk.Box(spacing=6)
        # collapsible section header (arrow + title), not a pressed-looking toggle
        self.q_toggle = Gtk.Button(css_classes=["flat"])
        qh = Gtk.Box(spacing=6)
        self.q_arrow = Gtk.Image(icon_name="pan-down-symbolic")
        self.q_title = label("Hàng đợi truyền", "heading")
        qh.append(self.q_arrow)
        qh.append(self.q_title)
        self.q_toggle.set_child(qh)

        def toggle(*_):
            open_ = not self.q_revealer.get_reveal_child()
            self.q_revealer.set_reveal_child(open_)
            self.q_arrow.set_from_icon_name("pan-down-symbolic" if open_ else "pan-end-symbolic")
        self.q_toggle.connect("clicked", toggle)
        qhead.append(self.q_toggle)
        qhead.append(Gtk.Box(hexpand=True))
        self.q_clear = Gtk.Button(icon_name="edit-clear-all-symbolic", tooltip_text="Xoá các mục đã xong",
                                  css_classes=["flat"], visible=False)
        self.q_clear.update_property([Gtk.AccessibleProperty.LABEL], ["Xoá các mục đã xong"])
        self.q_clear.connect("clicked", lambda *_: self.app.transfers.clear_finished())
        qhead.append(self.q_clear)
        self.append(qhead)
        self.q_head = qhead
        self.q_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.q_list.add_css_class("boxed-list")
        qsc = Gtk.ScrolledWindow(child=self.q_list, max_content_height=170,
                                 propagate_natural_height=True)
        self.q_revealer = Gtk.Revealer(child=qsc, reveal_child=True)
        self.append(self.q_revealer)
        self.q_rows: dict[str, tuple] = {}
        self.app.bus.subscribe("transfer", self._on_transfer)
        self._rebuild_queue()
        self.stack.set_visible_child_name("none")

    # ----------------------------------------------------------- attach
    def set_pane(self, pane) -> None:
        """Called when the active tab changes or its SSH state changes."""
        self.pane = pane
        target = pane.ssh if pane is not None else None
        if target is None or not target.ready:
            if self.conn and self.conn.key.startswith("manual:") and self.conn.session:
                return          # keep a manually opened connection on screen
            self.conn = None
            self.stack.set_visible_child_name("none")
            return
        # one browsing state per pane (its own folder), SFTP session shared per connection
        key = f"{target.key}|{target.socket}|{pane.pane_id}"
        conn = self.conns.get(key)
        if conn is None:
            info = {"user": target.user, "hostname": target.hostname, "port": target.port,
                    "alias": target.alias, "tab": self.window.tab_title_of(pane)}
            conn = Conn(key, target.label, target.ssh_args(), target.socket, info)
            self.conns[key] = conn
        conn.info["tab"] = self.window.tab_title_of(pane)
        if conn is self.conn and conn.session is not None and conn.session.alive and conn.cwd:
            # called again for the pane already on screen (the SSH watcher runs
            # every few seconds): nothing to reload, or the selection is lost
            self._update_card()
            return
        self._show_conn(conn)

    def open_manual(self, label_text: str, ssh_args: list[str], socket: str, info: dict) -> None:
        key = f"manual:{socket}"
        conn = self.conns.get(key) or Conn(key, label_text, ssh_args, socket, info)
        self.conns[key] = conn
        self._show_conn(conn)

    def _show_conn(self, conn: Conn) -> None:
        self.conn = conn
        self.stack.set_visible_child_name("browser")
        self._update_card()
        if conn.session is None or not conn.session.alive:
            self._connect(conn)
        else:
            self._list(conn.cwd or conn.session.home)

    def _update_card(self):
        c = self.conn
        if not c:
            return
        i = c.info
        target = f"{i.get('user')}@{i.get('alias') or i.get('hostname')}"
        self.conn_title.set_label(target)
        port = f":{i.get('port')}" if i.get("port") and int(i.get("port")) != 22 else ""
        via = f"theo tab \"{i.get('tab')}\"" if i.get("tab") else "kết nối riêng"
        self.conn_sub.set_label(f"{via} · {i.get('hostname')}{port}")
        self.conn_sub.set_tooltip_text("Panel Files luôn đi theo tab SSH đang mở; chuyển tab là đổi server/thư mục.")
        for cls in ("yellow", "red"):
            self.conn_dot.remove_css_class(cls)
        if c.state == "connecting":
            self.conn_dot.add_css_class("yellow")
            self.disc_btn.set_label("Ngắt")
        elif c.state == "lost":
            self.conn_dot.add_css_class("red")
            self.disc_btn.set_label("Nối lại")
        else:
            self.disc_btn.set_label("Ngắt")

    def _connect(self, conn: Conn) -> None:
        # another pane on the same connection already has a live SFTP session: share it
        for other in self.conns.values():
            if other is not conn and other.socket == conn.socket and other.session is not None \
                    and other.session.alive:
                conn.session = other.session
                conn.state = "ok"
                conn.cwd = conn.cwd or other.session.home
                if conn is self.conn:
                    self._update_card()
                    self._list(conn.cwd)
                return
        conn.state = "connecting"
        self._update_card()

        def work():
            try:
                s = SftpSession(conn.ssh_args).open()
                GLib.idle_add(self._connected, conn, s, None)
            except (SftpError, OSError) as e:
                GLib.idle_add(self._connected, conn, None, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _connected(self, conn, session, error):
        if error:
            conn.state = "lost"
            conn.error = error
            if conn is self.conn:
                self._show_error(f"Không mở được SFTP: {error}. Server có thể đã tắt ghép kênh "
                                 "(MaxSessions 1) hoặc tắt SFTP.")
                self._update_card()
            return False
        conn.session = session
        conn.state = "ok"
        conn.cwd = conn.cwd or session.home
        if conn is self.conn:
            self._update_card()
            self._list(conn.cwd)
        return False

    def _disconnect_or_reconnect(self):
        c = self.conn
        if not c:
            return
        if c.state == "lost":
            self._connect(c)
            return
        if c.session:
            c.session.close()
        for other in self.conns.values():         # panes sharing this connection
            if other.socket == c.socket:
                other.session = None
                other.state = "lost"
        from termdeck.ssh import mux
        if c.socket:
            threading.Thread(target=mux.exit_master, args=(c.socket,), daemon=True).start()
        c.state = "lost"
        self._update_card()
        self.window.toast(f"Đã ngắt {c.label}")

    # ----------------------------------------------------------- listing
    def _list(self, path: str):
        c = self.conn
        if not c or not c.session:
            return
        sess = c.session

        def work():
            try:
                norm = sess.normalize(path)
                entries = sess.listdir(norm)
                GLib.idle_add(self._listed, c, norm, entries, None)
            except Exception as e:
                GLib.idle_add(self._listed, c, path, None, e)
        threading.Thread(target=work, daemon=True).start()

    def _listed(self, conn, path, entries, error):
        if conn is not self.conn:
            return False
        if error is not None:
            if conn.session and not conn.session.alive:
                conn.state = "lost"
                self._update_card()
                self._show_error("Mất kết nối tới server.")
            else:
                self._show_error(f"{path}: {getattr(error, 'strerror', None) or error}")
            return False
        self.error_box.set_visible(False)
        same_folder = conn.cwd == path and getattr(self, "_listed_conn", None) is conn
        self._listed_conn = conn
        conn.cwd = path
        self.path_entry.set_text(path)
        self._set_crumbs(path)
        if not self.show_hidden:
            entries = [e for e in entries if not e.name.startswith(".")]
        if not same_folder:             # a refresh of the same folder keeps rows, so the selection survives
            self.table.store.remove_all()
        sync_store(self.table.store, [(e.name, e) for e in entries])
        self.table.resort()
        self.empty_hint.set_visible(not entries)
        self._update_buttons()
        return False

    def _edit_path(self):
        self.path_stack.set_visible_child_name("entry")
        self.path_entry.grab_focus()
        self.path_entry.select_region(0, -1)

    def _set_crumbs(self, path: str):
        clear_children(self.crumbs)
        home = self.conn.session.home if self.conn and self.conn.session else None
        parts = [p for p in path.split("/") if p]
        acc = ""
        b = Gtk.Button(icon_name="drive-harddisk-symbolic", tooltip_text="/", css_classes=["flat", "crumb"])
        b.connect("clicked", lambda *_: self.navigate("/"))
        self.crumbs.append(b)
        for i, part in enumerate(parts):
            acc += "/" + part
            self.crumbs.append(Gtk.Image(icon_name="go-next-symbolic", css_classes=["dim-label"],
                                         pixel_size=12))
            b = Gtk.Button(label=part, css_classes=["flat", "crumb"], tooltip_text=acc)
            if acc == home:
                b.set_child(Adw.ButtonContent(icon_name="go-home-symbolic", label=part))
            if i == len(parts) - 1:
                b.add_css_class("current")
            b.connect("clicked", lambda *_a, p=acc: self.navigate(p))
            self.crumbs.append(b)
        # keep the current folder in view
        adj = self.crumbs.get_parent().get_parent().get_hadjustment() \
            if isinstance(self.crumbs.get_parent(), Gtk.Viewport) else None
        if adj is not None:
            GLib.idle_add(lambda: (adj.set_value(adj.get_upper()), False)[1])

    def _show_error(self, text: str):
        self.error_label.set_label(text)
        self.error_box.set_visible(True)

    def _retry(self):
        c = self.conn
        if c and (c.session is None or not c.session.alive):
            self._connect(c)
        else:
            self.refresh()

    def navigate(self, path: str):
        if self.conn and self.conn.session:
            self._list(path or self.conn.session.home)

    def refresh(self):
        if self.conn and self.conn.cwd:
            self._list(self.conn.cwd)

    def go_up(self):
        if self.conn and self.conn.cwd:
            self._list(posixpath.dirname(self.conn.cwd.rstrip("/")) or "/")

    def go_home(self):
        if self.conn and self.conn.session:
            self._list(self.conn.session.home)

    def remote_dir(self) -> str | None:
        return self.conn.cwd if self.conn else None

    # ---------------------------------------------------- follow terminal
    def follow_tick(self, pane) -> None:
        """Called every second by the window for the active pane."""
        c = self.conn
        if not c or c.state != "ok" or pane is not self.pane or not self.follow_btn.get_active():
            return
        d = pane.osc7_remote_dir()
        if d:
            self._follow_to(c, d)
            return
        if not c.follow_ok or getattr(c, "_querying", False):
            return
        if time.time() - getattr(c, "_last_query", 0) < 2.5:
            return
        c._querying = True
        c._last_query = time.time()

        def work():
            try:
                r = subprocess.run(["ssh", *c.ssh_args, remote_cwd_script(pane.pane_id)], capture_output=True,
                                   text=True, timeout=5)
                out = r.stdout.strip().splitlines()
                d = out[-1] if r.returncode == 0 and out else None
            except (OSError, subprocess.TimeoutExpired):
                d = None
            GLib.idle_add(self._query_done, c, d)
        threading.Thread(target=work, daemon=True).start()

    def _query_done(self, c, d):
        c._querying = False
        if d is None:
            c._fails = getattr(c, "_fails", 0) + 1
            if c._fails >= 3:
                c.follow_ok = False
                self.follow_btn.set_active(False)
                self.follow_btn.set_tooltip_text("Theo thư mục của terminal: server này không hỗ trợ "
                                                 "(không phải Linux hoặc shell lạ). Hãy điều hướng bằng tay.")
            return False
        c._fails = 0
        self._follow_to(c, d)
        return False

    def _follow_to(self, c, d):
        if d != c.last_terminal_dir:
            c.last_terminal_dir = d
            if d != c.cwd and c is self.conn:
                self._list(d)

    # ------------------------------------------------------------ render
    @staticmethod
    def _mk_name():
        box = Gtk.Box(spacing=6)
        box.append(Gtk.Image(pixel_size=16))
        box.append(label(ellipsize=True))
        return box

    def _r_name(self, box, row):
        e: RemoteEntry = row.data
        img = box.get_first_child()
        img.set_from_icon_name("folder-symbolic" if e.is_dir else
                               "emblem-symbolic-link-symbolic" if e.is_link else "text-x-generic-symbolic")
        img.get_next_sibling().set_label(e.name)

    def _header_menu(self):
        group = Gio.SimpleActionGroup()
        menu = Gio.Menu()
        for cid, title in (("perms", "Quyền"), ("owner", "Chủ sở hữu")):
            act = Gio.SimpleAction.new_stateful(f"col-{cid}", None, GLib.Variant.new_boolean(False))
            act.connect("change-state", lambda a, v, cid=cid: (a.set_state(v), self.table.columns[cid].set_visible(v.get_boolean())))
            group.add_action(act)
            menu.append(title, f"files.col-{cid}")
        self.insert_action_group("files", group)
        for c in ("name", "size", "mtime"):
            self.table.columns[c].set_header_menu(menu)

    def _selected(self) -> list[RemoteEntry]:
        return [r.data for r in self.table.selected_rows()]

    def _update_buttons(self):
        n = len(self._selected())
        self.down_btn.set_sensitive(n > 0)
        self.down_btn.get_child().set_label(f"Tải về ({n})" if n > 1 else "Tải về")

    def _on_activate(self, _v, pos):
        row = self.table.row_at_position(pos)
        if row:
            self._activate_row(row)

    def _activate_row(self, row):
        e = row.data
        if e.is_dir:
            self._list(e.path)
        elif self.config.get("ssh", "double_click") == "edit":
            self.open_to_edit(e)
        else:
            self.download_selected([e])

    def _on_key(self, _c, keyval, _code, state):
        sel = self._selected()
        if keyval == Gdk.KEY_F2 and len(sel) == 1:
            self.rename(sel[0])
            return True
        if keyval == Gdk.KEY_Delete and sel:
            self.delete(sel)
            return True
        if keyval in (Gdk.KEY_c, Gdk.KEY_C) and state & Gdk.ModifierType.CONTROL_MASK and sel:
            self.get_clipboard().set("\n".join(e.path for e in sel))
            self.window.toast("Đã sao chép đường dẫn remote")
            return True
        if keyval == Gdk.KEY_F5:
            self.refresh()
            return True
        if keyval in (Gdk.KEY_l, Gdk.KEY_L) and state & Gdk.ModifierType.CONTROL_MASK:
            self._edit_path()
            return True
        if keyval == Gdk.KEY_BackSpace:
            self.go_up()
            return True
        return False

    def _context(self, x, y):
        row = self.table.row_at(x, y)
        if row is None:
            return
        if row.data not in self._selected():
            self.table.selection.unselect_all()
            self.table.select_row(row)
        sel = self._selected()
        one = sel[0] if len(sel) == 1 else None
        items = [
            ("Tải về", lambda: self.download_selected(sel)),
            ("Tải về tới…", lambda: self.download_to(sel)),
            ("Mở để sửa", (lambda: self.open_to_edit(one)) if one and not one.is_dir else None),
            ("", None),
            ("Đổi tên", (lambda: self.rename(one)) if one else None),
            ("Đổi quyền (chmod)…", (lambda: self.chmod(one)) if one else None),
            ("Sao chép đường dẫn", lambda: self.get_clipboard().set("\n".join(e.path for e in sel))),
            ("cd tới đây trong terminal", (lambda: self.cd_in_terminal(one)) if one and one.is_dir else None),
            ("", None),
            ("Xoá…", lambda: self.delete(sel)),
        ]
        popover_menu(self.table.view, items, x, y)

    # --------------------------------------------------------- file ops
    def _run(self, fn, ok_msg=None):
        c = self.conn

        def work():
            try:
                fn(c.session)
                GLib.idle_add(lambda: (self.refresh(), ok_msg and self.window.toast(ok_msg), False)[2])
            except Exception as e:
                msg = getattr(e, "strerror", None) or str(e)
                GLib.idle_add(lambda: (self._show_error(msg), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _ask_text(self, heading, initial, ok_label, cb):
        entry = Gtk.Entry(text=initial, activates_default=True)
        d = dialogs.alert(self.window, heading, "", [("cancel", "Huỷ", ""), ("ok", ok_label, "suggested")],
                          lambda r: cb(entry.get_text().strip()) if r == "ok" and entry.get_text().strip() else None,
                          extra=entry, default="ok")
        entry.grab_focus()
        return d

    def new_folder(self):
        if not self.conn or not self.conn.cwd:
            return
        cwd = self.conn.cwd
        self._ask_text("Thư mục mới", "", "Tạo",
                       lambda name: self._run(lambda s: s.mkdir(posixpath.join(cwd, name))))

    def rename(self, e: RemoteEntry):
        self._ask_text(f"Đổi tên \"{e.name}\"", e.name, "Đổi tên",
                       lambda name: self._run(lambda s: s.rename(e.path, posixpath.join(posixpath.dirname(e.path), name))))

    def chmod(self, e: RemoteEntry):
        self._ask_text(f"Đổi quyền \"{e.name}\" (dạng số, ví dụ 644)", f"{e.mode & 0o7777:o}", "Đổi",
                       lambda v: self._run(lambda s: s.chmod(e.path, int(v, 8)), "Đã đổi quyền")
                       if all(ch in "01234567" for ch in v) else self.window.toast("Quyền phải là số hệ 8, ví dụ 644"))

    def delete(self, sel: list[RemoteEntry]):
        n_dirs = sum(1 for e in sel if e.is_dir)
        what = f"{len(sel) - n_dirs} file và {n_dirs} thư mục" if n_dirs else f"{len(sel)} file"
        names = ", ".join(e.name for e in sel[:5]) + ("…" if len(sel) > 5 else "")
        dialogs.confirm(self.window, f"Xoá {what} trên server?",
                        f"{names}\nServer không có thùng rác: không khôi phục được.", "Xoá",
                        lambda: self._run(lambda s: [s.remove(e.path) for e in sel], f"Đã xoá {what}"))

    def cd_in_terminal(self, e: RemoteEntry):
        if self.pane and self.pane.ssh:
            self.pane.feed(f"cd {shlex.quote(e.path)}\n")
            self.pane.term.grab_focus()

    # -------------------------------------------------------- transfers
    def _target(self):
        c = self.conn
        if not c or not c.session:
            return None
        return c

    def upload(self, paths: list[str], remote_dir: str | None = None):
        c = self._target()
        if not c:
            self.window.toast("Chưa có kết nối SFTP.")
            return
        rd = remote_dir or c.cwd
        self.app.transfers.upload(paths, rd, c.ssh_args, c.key, c.label)
        self.window.toast(f"Đang tải lên {len(paths)} mục tới {rd}")

    def pick_upload(self, folder: bool):
        dlg = Gtk.FileDialog(title="Chọn thư mục để tải lên" if folder else "Chọn file để tải lên")

        def done(d, res):
            try:
                if folder:
                    f = d.select_folder_finish(res)
                    files = [f] if f else []
                else:
                    lm = d.open_multiple_finish(res)
                    files = [lm.get_item(i) for i in range(lm.get_n_items())]
            except GLib.Error:
                return
            paths = [f.get_path() for f in files if f.get_path()]
            if paths:
                self.upload(paths)
        if folder:
            dlg.select_folder(self.window, None, done)
        else:
            dlg.open_multiple(self.window, None, done)

    def download_selected(self, sel=None, dest: str | None = None):
        c = self._target()
        sel = sel if sel is not None else self._selected()
        if not c or not sel:
            return
        dest = dest or self.config.download_dir()
        os.makedirs(dest, exist_ok=True)
        items = [(e.path, e.is_dir, e.size, e.mtime) for e in sel]
        sess = c.session

        def work():
            # walking remote directories can take a moment: keep it off the UI thread
            lister = None
            if any(i[1] for i in items):
                try:
                    lister = SftpSession(c.ssh_args).open()
                except Exception:
                    lister = sess
            self.app.transfers.download(items, dest, c.ssh_args, c.key, c.label, lister=lister)
            if lister is not None and lister is not sess:
                lister.close()
        threading.Thread(target=work, daemon=True).start()
        self.window.toast(f"Đang tải về {len(sel)} mục vào {dest}")

    def download_to(self, sel=None):
        sel = sel if sel is not None else self._selected()
        dlg = Gtk.FileDialog(title="Tải về tới thư mục")

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self.download_selected(sel, f.get_path())
        dlg.select_folder(self.window, None, done)

    # ---------------------------------------------------- open to edit
    def open_to_edit(self, e: RemoteEntry):
        c = self._target()
        if not c:
            return
        if e.size > EDIT_LIMIT:
            self.window.toast("Mở để sửa chỉ dùng cho file dưới 20 MB.")
            return
        tmpdir = tempfile.mkdtemp(prefix="termdeck-edit-")
        local = os.path.join(tmpdir, e.name)
        sess = c.session

        def work():
            try:
                with sess.lock:
                    sess.sftp.get(e.path, local)
                GLib.idle_add(self._edit_ready, c, e.path, local)
            except Exception as ex:
                GLib.idle_add(lambda: (self.window.toast(f"Không tải được: {ex}"), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _edit_ready(self, c, remote, local):
        gf = Gio.File.new_for_path(local)
        mon = gf.monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        state = {"timer": 0}

        def changed(_m, _f, _o, ev):
            if ev not in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                          Gio.FileMonitorEvent.RENAMED, Gio.FileMonitorEvent.MOVED_IN):
                return
            if state["timer"]:
                GLib.source_remove(state["timer"])
            state["timer"] = GLib.timeout_add(700, push)

        def push():
            state["timer"] = 0

            def work():
                try:
                    s = c.session if c.session and c.session.alive else SftpSession(c.ssh_args).open()
                    with s.lock:
                        s.sftp.put(local, remote)
                    GLib.idle_add(lambda: (self.window.toast(f"Đã lưu lên server: {posixpath.basename(remote)}"), False)[1])
                except Exception as ex:
                    GLib.idle_add(lambda: (self.window.toast(f"Không lưu lên server được: {ex}"), False)[1])
            threading.Thread(target=work, daemon=True).start()
            return False
        mon.connect("changed", changed)
        self.editing[local] = (mon, c, remote)
        Gtk.FileLauncher.new(gf).launch(self.window, None, None, None)
        self.window.toast("Đã mở bản tạm. Mỗi lần bạn lưu, app tự tải lên lại.")
        return False

    # ----------------------------------------------------- drag and drop
    def _setup_dnd(self):
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.connect("enter", self._drop_motion)
        target.connect("motion", self._drop_motion)
        target.connect("leave", lambda *_: self._drop_leave())
        target.connect("drop", self._drop)
        self.table.view.add_controller(target)

        self.table.enable_drag_select(self._activate_row, self._drag_content,
                                      lambda: setattr(self, "_dragging_out", False))

    def _drop_dir_at(self, x, y) -> str | None:
        row = self.table.row_at(x, y)
        if row and row.data.is_dir:
            return row.data.path
        return self.conn.cwd if self.conn else None

    def _drop_motion(self, _t, x, y):
        d = self._drop_dir_at(x, y)
        self.list_overlay.get_child().add_css_class("drop-zone")
        self.drop_hint.set_label(f"Thả để tải lên {d}")
        self.drop_hint.set_visible(True)
        return Gdk.DragAction.COPY

    def _drop_leave(self):
        self.list_overlay.get_child().remove_css_class("drop-zone")
        self.drop_hint.set_visible(False)

    def _drop(self, _t, value, x, y):
        self._drop_leave()
        if getattr(self, "_dragging_out", False):
            return False
        paths = [f.get_path() for f in value.get_files() if f.get_path()]
        if paths:
            self.upload(paths, self._drop_dir_at(x, y))
            return True
        return False

    def _drag_content(self):
        sel = self._selected()
        if not sel:
            return None
        if any(e.is_dir for e in sel) or sum(e.size for e in sel) > DRAG_LIMIT:
            self.window.toast("Kéo ra ngoài dùng cho file dưới 20 MB. Với thư mục hoặc file lớn, "
                              "dùng Tải về / Tải về tới….")
            return None
        c = self._target()
        if not c:
            return None
        stage = tempfile.mkdtemp(prefix="termdeck-drag-")
        files = []
        try:
            with c.session.lock:
                for e in sel:
                    p = os.path.join(stage, e.name)
                    c.session.sftp.get(e.path, p)
                    os.utime(p, (e.mtime, e.mtime))
                    files.append(Gio.File.new_for_path(p))
        except Exception as ex:
            self.window.toast(f"Không tải được để kéo ra: {ex}")
            return None
        self._dragging_out = True
        flist = Gdk.FileList.new_from_list(files)
        return Gdk.ContentProvider.new_for_value(GObject.Value(Gdk.FileList, flist))

    # ------------------------------------------------------ queue view
    def _on_transfer(self, job):
        self._rebuild_queue() if job is None or job.id not in self.q_rows else self._update_job_row(job)
        done, total, left = self.app.transfers.totals()
        self.window.statusbar.update_transfers(done, total, left)
        if job is not None and job.state == DONE and not job.parent and not getattr(job, "_notified", False):
            job._notified = True
            if job.size > 50 * 1024 * 1024 or (job.finished - job.started) > 30:
                self.window.notify("Truyền file xong", f"{job.name} ({human_size(job.size)})")
            if job.direction == UP and self.conn and self.conn.key == job.host_key:
                self.refresh()
        elif job is not None and job.state == DONE and job.direction == UP and self.conn \
                and self.conn.key == job.host_key and job.parent is None:
            self.refresh()

    def _rebuild_queue(self):
        clear_children(self.q_list)
        self.q_rows = {}
        jobs = self.app.transfers.jobs
        for job in jobs:
            self._add_job_row(job)
        self.q_title.set_label(f"Hàng đợi truyền ({len(jobs)})" if jobs else "Hàng đợi truyền")
        self.q_list.set_visible(bool(jobs))
        self.q_clear.set_visible(any(j.finished for j in jobs))
        self.q_head.set_visible(bool(jobs))
        self.q_revealer.set_visible(bool(jobs))

    def _add_job_row(self, job: Job):
        box = Gtk.Box(spacing=8, margin_top=4, margin_bottom=4, margin_start=8, margin_end=8)
        arrow = label("↑" if job.direction == UP else "↓", "heading")
        box.append(arrow)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        name = label(job.name + (f"  ({len(job.children)} file)" if job.is_dir else ""), "small", ellipsize=True)
        name.set_tooltip_text(f"{job.local} ⇄ {job.host_label}:{job.remote}")
        col.append(name)
        bar = level_bar()
        col.append(bar)
        info = label("", "dim", "tiny", ellipsize=True)
        col.append(info)
        box.append(col)
        cancel = Gtk.Button(icon_name="process-stop-symbolic", tooltip_text="Huỷ", valign=Gtk.Align.CENTER)
        cancel.add_css_class("flat")
        cancel.connect("clicked", lambda *_: self.app.transfers.cancel(job))
        box.append(cancel)
        row = Gtk.ListBoxRow(child=box, activatable=False)
        self.q_list.append(row)
        self.q_rows[job.id] = (bar, info, cancel)
        self._update_job_row(job)
        self.q_list.set_visible(True)

    def _update_job_row(self, job: Job):
        w = self.q_rows.get(job.id)
        if not w:
            return
        bar, info, cancel = w
        frac = job.fraction
        set_level(bar, frac, "bad" if job.state == ERROR else "ok")
        if job.state == RUNNING:
            eta = job.eta
            info.set_label(f"{frac * 100:.0f}% · {human_size(job.speed)}/s" +
                           (f" · còn {human_duration(eta)}" if eta is not None else ""))
        elif job.state == DONE:
            info.set_label(f"Xong · {human_size(job.size)}")
        elif job.state == ERROR:
            info.set_label(f"Lỗi: {job.error}")
            info.set_tooltip_text(job.error)
        elif job.state == CANCELLED:
            info.set_label("Đã huỷ")
        elif job.state == SKIPPED:
            info.set_label("Bỏ qua (trùng tên)")
        else:
            info.set_label("Đang chờ")
        cancel.set_visible(job.active)

    # ----------------------------------------------------- manual connect
    def manual_connect_dialog(self, preset: str = ""):
        entry = Gtk.Entry(text=preset, placeholder_text="user@host:port", activates_default=True)

        def go(r):
            if r != "ok":
                return
            from termdeck.ssh.hosts import parse_target
            user, host, port = parse_target(entry.get_text())
            if not host:
                return
            argv = []
            if port:
                argv += ["-p", str(port)]
            argv.append(f"{user}@{host}" if user else host)
            self.connect_background(argv, f"{user + '@' if user else ''}{host}",
                                    {"user": user, "hostname": host, "port": port or 22, "alias": host})
        dialogs.alert(self.window, "Kết nối tới host", "Mở một kết nối riêng cho panel Files. "
                      "Nếu cần mật khẩu, app sẽ hỏi trong một hộp thoại.",
                      [("cancel", "Huỷ", ""), ("ok", "Kết nối", "suggested")], go, extra=entry, default="ok")

    def connect_background(self, argv: list[str], label_text: str, info: dict, ticket: str | None = None):
        from termdeck.ssh import mux
        self.window.toast(f"Đang kết nối {label_text}…")
        persist = self.config.get("ssh", "persist_minutes")

        def work():
            sock, err = mux.open_master(argv, persist, ticket)
            GLib.idle_add(self._bg_done, sock, err, label_text, argv, info)
        threading.Thread(target=work, daemon=True).start()

    def _bg_done(self, sock, err, label_text, argv, info):
        if not sock:
            if "Host key verification failed" in err:
                err += " Hãy SSH tới host này một lần trong terminal để xác nhận fingerprint."
            self.window.toast(f"Không kết nối được {label_text}: {err}")
            return False
        dest = argv[-1]
        info = dict(info, tab="")
        self.open_manual(label_text, ["-S", sock, "-o", "BatchMode=yes", dest], sock, info)
        self.window.show_panel("files")
        return False
