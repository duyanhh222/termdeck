"""Panel Monitor (PLAN 6)."""

from __future__ import annotations

import os
import signal
import time

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from termdeck.events import human_duration, human_size
from termdeck.monitor.describe import Describer, short_path
from termdeck.monitor.grouping import Group, group_processes
from termdeck.monitor.sampler import ProcInfo
from termdeck.ui import dialogs
from termdeck.ui.widgets import (Column, Graph, TreeTable, fmt_cpu, label, level_bar,
                                 popover_menu, right_click, set_level)

PROTECTED_NAMES = {"systemd", "gnome-shell", "Xorg", "Xwayland", "pipewire", "pipewire-pulse",
                   "dbus-daemon", "dbus-broker", "gnome-session-b", "gdm-wayland-ses",
                   "gdm-x-session"}
# other users' (mostly root's) processes whose death takes the session or the machine down
ROOT_PROTECTED_PREFIXES = ("systemd", "gdm", "dbus", "polkit", "login", "init", "NetworkManager",
                           "wpa_supplicant", "udisksd", "accounts-daemon")


_theme = None


def set_app_icon(img, icon: str) -> None:
    global _theme
    if _theme is None:
        _theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    if icon and icon.startswith("/") and os.path.exists(icon):
        img.set_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(icon)))
    elif icon and _theme.has_icon(icon):
        img.set_from_icon_name(icon)
    else:
        img.set_from_icon_name("application-x-executable-symbolic")


def mem_class(fraction: float) -> str:
    return "bad" if fraction > 0.2 else "warn" if fraction > 0.1 else "yellow" if fraction > 0.05 else "gray"


class MonitorPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.describer = Describer()
        self.titles: dict[int, str] = {}       # pid -> what it runs ("mcp-proxy-for-aws")
        self.subs: dict[int, str] = {}         # pid -> where it comes from (second line)
        self.window = window
        self.config = window.app.config
        self.set_margin_start(10)
        self.set_margin_end(10)
        self.set_margin_bottom(8)
        self.snap = None
        self.per_core = False
        self.grouped = True
        self.filter_text = ""
        self.mem_total = 1

        # 1. graphs
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.add_css_class("card")
        card.add_css_class("graph-card")
        self.cpu_title = label("CPU", "heading")
        self.cpu_info = label("", "dim", "small", "numeric")
        top = Gtk.Box(spacing=8)
        top.append(self.cpu_title)
        top.append(self.cpu_info)
        card.append(top)
        self.cpu_graph = Graph(height=48)
        self.cpu_graph.set_tooltip_text("Bấm để chuyển giữa tổng và từng nhân")
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self._toggle_cores())
        self.cpu_graph.add_controller(click)
        card.append(self.cpu_graph)
        self.ram_title = label("RAM", "heading")
        self.ram_info = label("", "dim", "small", "numeric")
        top2 = Gtk.Box(spacing=8)
        top2.append(self.ram_title)
        top2.append(self.ram_info)
        card.append(top2)
        self.ram_graph = Graph(height=40, colors=["#9141ac"])
        card.append(self.ram_graph)
        self.append(card)

        # 2. filter + group toggle
        bar = Gtk.Box(spacing=6)
        self.filter = Gtk.SearchEntry(hexpand=True,
                                      placeholder_text="Lọc theo tên, lệnh, PID hoặc :cổng")
        self.filter.connect("search-changed", self._on_filter)
        bar.append(self.filter)
        self.group_btn = Gtk.ToggleButton(icon_name="view-list-bullet-symbolic", active=True,
                                          tooltip_text="Gộp theo ứng dụng")
        self.group_btn.connect("toggled", self._on_group_toggle)
        bar.append(self.group_btn)
        self.append(bar)

        # 3-4. table
        cols = [
            Column("Tên", self._r_name, self._mk_name, expand=True, tree=True, id="name",
                   sort_key=lambda d: (d.name if isinstance(d, Group) else self.title_of(d)).lower()),
            Column("CPU %", self._r_cpu, width=70, xalign=1, id="cpu",
                   sort_key=lambda d: d.cpu),
            Column("RAM", self._r_mem, self._mk_mem, width=96, id="mem",
                   sort_key=lambda d: d.mem),
            Column("PID", self._r_pid, width=70, xalign=1, id="pid",
                   sort_key=lambda d: d.main.pid if isinstance(d, Group) else d.pid),
            Column("Người dùng", self._r_user, width=90, id="user", visible=False,
                   sort_key=lambda d: (d.main if isinstance(d, Group) else d).user),
            Column("Thời gian chạy", self._r_uptime, width=110, id="uptime", visible=False,
                   sort_key=lambda d: -(d.main if isinstance(d, Group) else d).create_time),
            Column("Luồng", self._r_threads, width=60, xalign=1, id="threads", visible=False,
                   sort_key=lambda d: sum(p.threads for p in d.procs) if isinstance(d, Group) else d.threads),
            Column("Cổng", self._r_ports, width=90, id="ports", visible=False,
                   sort_key=lambda d: len(self._ports(d))),
        ]
        self.table = TreeTable(cols, tree=True)
        self.table.sort_by("mem", True)
        self.table.view.connect("activate", self._on_activate)
        self.table.selection.connect("selection-changed", lambda *_: self._update_footer())
        right_click(self.table.view, self._context_menu)
        self._setup_header_menu()
        frame = Gtk.Frame(child=self.table)
        frame.set_vexpand(True)
        self.append(frame)

        # 6. footer
        foot = Gtk.Box(spacing=8)
        self.count_label = label("", "dim-label", "caption", ellipsize=True)
        self.count_label.set_hexpand(True)
        foot.append(self.count_label)
        self.kill_btn = Gtk.Button(label="Kết thúc")
        self.kill_btn.add_css_class("destructive-action")
        self.kill_btn.set_visible(False)            # only when something killable is selected
        self.kill_btn.connect("clicked", lambda *_: self._kill_selected())
        foot.append(self.kill_btn)
        self.append(foot)

    # ------------------------------------------------------------ columns
    def fit_width(self, width: int) -> None:
        """Narrow panel: drop the PID column so names stay readable (PID is in the tooltip)."""
        self.table.columns["pid"].set_visible(width >= 430)

    def _setup_header_menu(self):
        self.user_columns: dict[str, bool] = {}
        group = Gio.SimpleActionGroup()
        menu = Gio.Menu()
        for cid, title in (("user", "Người dùng"), ("uptime", "Thời gian chạy"),
                           ("threads", "Luồng"), ("ports", "Cổng")):
            act = Gio.SimpleAction.new_stateful(f"col-{cid}", None, GLib.Variant.new_boolean(False))

            def on_change(a, value, cid=cid):
                self.user_columns[cid] = value.get_boolean()
                a.set_state(value)
                self.table.columns[cid].set_visible(value.get_boolean())
            act.connect("change-state", on_change)
            group.add_action(act)
            menu.append(title, f"monitor.col-{cid}")
        self.insert_action_group("monitor", group)
        for c in ("name", "cpu", "mem", "pid"):
            self.table.columns[c].set_header_menu(menu)

    def title_of(self, p: ProcInfo) -> str:
        return self.titles.get(p.pid) or p.name

    @staticmethod
    def _mk_name():
        box = Gtk.Box(spacing=6)
        img = Gtk.Image(pixel_size=16, valign=Gtk.Align.CENTER)
        box.append(img)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        texts.append(label(ellipsize=True))
        sub = label("", "dim-label", "caption", ellipsize=True)
        sub.set_ellipsize(Pango.EllipsizeMode.END)
        texts.append(sub)
        box.append(texts)
        return box

    def _r_name(self, box, row):
        d = row.data
        img = box.get_first_child()
        texts = img.get_next_sibling()
        lb = texts.get_first_child()
        sub = lb.get_next_sibling()
        if isinstance(d, Group):
            lb.set_label(f"{d.name} ({len(d.procs)})")
            if d.icon == "docker":
                img.set_from_icon_name("package-x-generic-symbolic")
            elif d.root is not None:
                img.set_from_icon_name("utilities-terminal-symbolic")
            else:
                set_app_icon(img, d.icon)
            subtitle = d.subtitle
            tip = d.name + (f"\n{d.subtitle}" if d.subtitle else "")
            if d.root is not None:
                tip += f"\nLệnh gốc: {d.root.display_cmd()[:300]}"
                rcwd = self.describer.cwd(d.root)
                if rcwd:
                    tip += f"\nThư mục: {short_path(rcwd)}"
        else:
            lb.set_label(self.title_of(d))
            img.set_from_icon_name("system-run-symbolic" if d.mine else "dialog-password-symbolic")
            subtitle = self.subs.get(d.pid, "")
            cwd = self.describer.cwd(d)
            tip = f"PID {d.pid} · {d.user}\n" + d.display_cmd()[:400] + \
                (f"\nThư mục: {short_path(cwd)}" if cwd else "")
        sub.set_label(subtitle)
        sub.set_visible(bool(subtitle))
        box.set_tooltip_text(tip)
        lb.set_opacity(1.0 if (d.main.mine if isinstance(d, Group) else d.mine) else 0.65)

    def _r_cpu(self, lb, row):
        cpu = row.data.cpu
        if not self.config.get("monitor", "cpu_per_core") and self.snap:
            cpu /= self.snap.ncpu
        lb.set_label(fmt_cpu(cpu))
        for c in ("num-warn", "num-bad"):
            lb.remove_css_class(c)
        per_core = row.data.cpu
        if per_core > 80:
            lb.add_css_class("num-bad")
        elif per_core > 30:
            lb.add_css_class("num-warn")

    @staticmethod
    def _mk_mem():
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        box.append(label(xalign=1))
        box.get_first_child().add_css_class("numeric")
        box.append(level_bar())
        return box

    def _r_mem(self, box, row):
        lb = box.get_first_child()
        bar = lb.get_next_sibling()
        mem = row.data.mem
        lb.set_label(human_size(mem))
        f = mem / self.mem_total
        set_level(bar, min(1.0, f * 4), mem_class(f))

    def _r_pid(self, lb, row):
        d = row.data
        lb.set_label("" if isinstance(d, Group) else str(d.pid))

    def _r_user(self, lb, row):
        d = row.data
        lb.set_label((d.main if isinstance(d, Group) else d).user)

    def _r_uptime(self, lb, row):
        d = row.data
        p = d.main if isinstance(d, Group) else d
        lb.set_label(human_duration(time.time() - p.create_time))

    def _r_threads(self, lb, row):
        d = row.data
        lb.set_label(str(sum(p.threads for p in d.procs) if isinstance(d, Group) else d.threads))

    def _ports(self, d):
        procs = d.procs if isinstance(d, Group) else [d]
        return sorted({x for p in procs for x in p.ports})

    def _r_ports(self, lb, row):
        lb.set_label(" ".join(f":{p}" for p in self._ports(row.data)))

    # ------------------------------------------------------------- update
    def _toggle_cores(self):
        self.per_core = not self.per_core
        if self.snap:
            self._update_graphs(self.snap)

    def _on_filter(self, entry):
        self.filter_text = entry.get_text().strip().lower()
        if self.snap:
            self.update(self.snap)

    def _on_group_toggle(self, btn):
        self.grouped = btn.get_active()
        self.table.store.remove_all()
        if self.snap:
            self.update(self.snap)

    def _match(self, p: ProcInfo) -> bool:
        t = self.filter_text
        if not t:
            return True
        if t.startswith(":") and t[1:].isdigit():
            return int(t[1:]) in p.ports
        if t.isdigit() and str(p.pid) == t:
            return True
        if t in p.name.lower() or t in " ".join(p.cmdline).lower():
            return True
        # also by origin: project folder, container, terminal app ("unity", "dime-mysql")
        return t in self.describer.subtitle(p).lower() or t in self.title_of(p).lower()

    def _update_graphs(self, s):
        ncpu = s.ncpu
        self.cpu_info.set_label(f"{s.cpu:.0f}% · {ncpu} nhân · load {s.load[0]:.2f} {s.load[1]:.2f} {s.load[2]:.2f}")
        if self.per_core:
            hist = self.window.app.sampler_core_history
            self.cpu_graph.set_values(*hist)
            self.cpu_title.set_label("CPU (từng nhân)")
        else:
            self.cpu_graph.set_values(s.cpu_history)
            self.cpu_title.set_label("CPU")
        swap = f" · swap {human_size(s.swap_used)} / {human_size(s.swap_total, 0)}" if s.swap_total else ""
        self.ram_info.set_label(f"{human_size(s.mem_used)} / {human_size(s.mem_total, 0)}{swap}")
        self.ram_graph.set_values(s.mem_history)

    def update(self, s) -> None:
        self.snap = s
        self.mem_total = s.mem_total or 1
        if not self.get_mapped():
            return
        self._update_graphs(s)
        d = self.describer
        d.begin(s.procs)
        self.titles = {pid: d.title(p)[0] for pid, p in s.procs.items()}
        procs = {pid: p for pid, p in s.procs.items() if self._match(p)}
        from termdeck.ui.widgets import sync_store
        if self.grouped:
            groups = group_processes(procs, describer=d)
            subs = {}
            for g in groups:
                for p in g.procs:
                    subs[p.pid] = d.subtitle(p, g.root, g.host) if len(g.procs) > 1 else d.subtitle(p)
            self.subs = subs
            items = []
            for g in groups:
                if len(g.procs) == 1:
                    items.append((f"p:{g.procs[0].pid}", g.procs[0]))
                else:
                    items.append((f"g:{g.key}", g))
            rows = sync_store(self.table.store, items, has_children=lambda d: isinstance(d, Group))
            for key, row in rows.items():
                if isinstance(row.data, Group) and row.children is not None:
                    sync_store(row.children, [(p.pid, p) for p in
                                              sorted(row.data.procs, key=lambda p: -p.mem)])
        else:
            self.subs = {pid: d.subtitle(p) for pid, p in procs.items()}
            sync_store(self.table.store, [(p.pid, p) for p in procs.values()])
        self.table.resort()
        n = len(s.procs)
        interval = self.config.get("monitor", "interval")
        mem_kind = "PSS" if s.pss_available else "RSS"
        self.count_label.set_label(f"{n} tiến trình · cập nhật mỗi {interval} giây · RAM tính theo {mem_kind}")
        self._update_footer()

    def _update_footer(self):
        row = self.table.selected()
        ok = row is not None and self._killable(row.data)
        self.kill_btn.set_visible(ok)
        if ok:
            self.kill_btn.set_tooltip_text(f"Kết thúc {self._name_of(row.data)} (Delete)")

    # ------------------------------------------------------------ actions
    def protected_pids(self) -> set[int]:
        out = {1, os.getpid()}
        for pane in self.window.all_panes():
            if pane.pid > 0:
                out.add(pane.pid)
        if self.snap:
            for p in self.snap.procs.values():
                # the session's own plumbing, and kernel threads (children of kthreadd, PID 2)
                if (p.name in PROTECTED_NAMES or p.pid == 2 or p.ppid == 2
                        or (not p.mine and p.name.startswith(ROOT_PROTECTED_PREFIXES))):
                    out.add(p.pid)
        return out

    def _procs_of(self, d) -> list[ProcInfo]:
        return list(d.procs) if isinstance(d, Group) else [d]

    def _killable(self, d) -> bool:
        prot = self.protected_pids()
        procs = self._procs_of(d)
        return bool(procs) and all(p.pid not in prot for p in procs)

    def _needs_admin(self, d) -> bool:
        return any(not p.mine for p in self._procs_of(d))

    def _name_of(self, d) -> str:
        return d.name if isinstance(d, Group) else f"{self.title_of(d)} (PID {d.pid})"

    def _kill(self, d, force=False):
        procs = self._procs_of(d)
        name = self._name_of(d)
        refresh = self.window.app.sampler.refresh_now
        if self._needs_admin(d) and not force:
            owners = ", ".join(sorted({p.user for p in procs if not p.mine}))
            dialogs.confirm(self.window, f"Kết thúc {name}?",
                            f"Tiến trình này thuộc người dùng khác ({owners}), có thể là dịch vụ hệ thống. "
                            "Bạn sẽ được hỏi mật khẩu admin.", "Kết thúc",
                            lambda: dialogs.terminate(self.window, procs, name, refresh))
            return
        if force:
            dialogs.confirm(self.window, f"Buộc dừng {name}?",
                            "Tiến trình bị dừng ngay, dữ liệu chưa lưu của nó sẽ mất."
                            + (" Bạn sẽ được hỏi mật khẩu admin." if self._needs_admin(d) else ""),
                            "Buộc dừng",
                            lambda: dialogs.send_signal(self.window, procs, signal.SIGKILL, name, refresh))
            return
        if isinstance(d, Group):
            dialogs.confirm(self.window, f"Kết thúc {len(procs)} tiến trình của {d.name}?",
                            "Gửi yêu cầu kết thúc (SIGTERM) tới cả nhóm.", "Kết thúc",
                            lambda: dialogs.terminate(self.window, procs, name, self.window.app.sampler.refresh_now))
        else:
            dialogs.terminate(self.window, procs, name, self.window.app.sampler.refresh_now)

    def _kill_selected(self):
        row = self.table.selected()
        if row:
            self._kill(row.data)

    def _on_activate(self, _view, pos):
        row = self.table.row_at_position(pos)
        if row and not isinstance(row.data, Group):
            self.window.show_process_details(row.data)

    def _context_menu(self, x, y):
        row = self.table.row_at(x, y)
        if row is None:
            return
        self.table.select_row(row)
        d = row.data
        ok = self._killable(d)
        p = d.main if isinstance(d, Group) else d
        stopped = p.status == "stopped"
        admin = "  (được bảo vệ)" if not ok else "  (cần quyền admin)" if self._needs_admin(d) else ""
        items = [
            ("Kết thúc (SIGTERM)" + admin, (lambda: self._kill(d)) if ok else None),
            ("Buộc dừng (SIGKILL)" + admin, (lambda: self._kill(d, True)) if ok else None),
            ("Tiếp tục (SIGCONT)" if stopped else "Tạm dừng (SIGSTOP)",
             (lambda: dialogs.send_signal(self.window, self._procs_of(d),
                                          signal.SIGCONT if stopped else signal.SIGSTOP,
                                          self._name_of(d))) if ok else None),
            ("", None),
            ("Mở terminal tại thư mục làm việc", lambda: self._open_cwd(p)),
            ("Sao chép dòng lệnh", lambda: self._copy(p.display_cmd())),
            ("Chi tiết", lambda: self.window.show_process_details(p)),
        ]
        popover_menu(self.table.view, items, x, y)

    def _open_cwd(self, p):
        try:
            cwd = os.readlink(f"/proc/{p.pid}/cwd")
        except OSError:
            self.window.toast("Không đọc được thư mục làm việc của tiến trình này.")
            return
        self.window.new_tab(cwd=cwd)

    def _copy(self, text):
        Gdk.Display.get_default().get_clipboard().set(text)
        self.window.toast("Đã sao chép dòng lệnh")

    def select_pid(self, pid: int) -> None:
        self.filter.set_text(str(pid))
