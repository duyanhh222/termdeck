"""Main window (PLAN 4): header with tabs, Hosts sidebar, terminal area, side panel, status bar."""

from __future__ import annotations

import os
import shlex
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from termdeck.events import human_size
from termdeck.terminal.tab import TabContent, TerminalPane
from termdeck.ui import dialogs
from termdeck.ui.cleaner_panel import CleanerPanel
from termdeck.ui.disk_panel import DiskPanel
from termdeck.ui.files_panel import FilesPanel
from termdeck.ui.hosts_sidebar import HostsSidebar, QuickConnect
from termdeck.ui.monitor_panel import MonitorPanel
from termdeck.ui.statusbar import StatusBar
from termdeck.ui.widgets import popover_menu

PANELS = [("monitor", "Monitor", "org.gnome.SystemMonitor-symbolic"),
          ("disk", "Ổ đĩa", "drive-harddisk-symbolic"),
          ("cleaner", "Dọn dẹp", "user-trash-symbolic"),
          ("files", "Files", "folder-remote-symbolic")]


def dot_icon(color: str) -> Gio.Icon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16">'
           f'<circle cx="8" cy="8" r="5" fill="{color}"/></svg>')
    return Gio.BytesIcon.new(GLib.Bytes.new(svg.encode()))


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="TermDeck")
        self.app = app
        self.state = app.window_state
        st = self.state.data
        self.set_default_size(st["width"], st["height"])
        self.set_size_request(720, 420)
        if st.get("maximized"):
            self.maximize()
        self.muted_alerts: set[str] = set()
        self.cpu_over: dict[int, float] = {}
        self._watch_busy = False
        self._last_page = None
        self._prev_panel = st.get("panel_page", "monitor")
        # Files follows the active tab: shown for SSH tabs unless the user picked
        # another panel while on an SSH tab.
        self._want_files = bool(app.config.get("ssh", "auto_open_files"))
        self._auto_switch = False

        # ---------------------------------------------------------- header
        self.tab_view = Adw.TabView()
        self.tab_view.connect("notify::selected-page", self._on_page_changed)
        self.tab_view.connect("close-page", self._on_close_page)
        self.tab_view.connect("page-detached", self._on_page_detached)
        self.tab_view.connect("setup-menu", self._on_setup_menu)
        self.tab_view.connect("create-window", lambda *_: self.app.new_window().tab_view)
        self.tab_view.set_menu_model(self._tab_menu_model())
        # Like GNOME Console: the tab bar sits under the header and only shows with 2+ tabs
        self.tab_bar = Adw.TabBar(view=self.tab_view, autohide=True, expand_tabs=True)

        header = Adw.HeaderBar()
        self.win_title = Adw.WindowTitle(title="TermDeck")
        header.set_title_widget(self.win_title)
        self.hosts_btn = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", tooltip_text="Danh sách host (F8)")
        self.hosts_btn.connect("toggled", lambda b: self._set_hosts_visible(b.get_active()))
        header.pack_start(self.hosts_btn)
        self.new_btn = Adw.SplitButton(icon_name="tab-new-symbolic", tooltip_text="Tab mới (Ctrl+Shift+T)")
        self.new_btn.connect("clicked", lambda *_: self.new_tab())
        self.new_pop = Gtk.Popover()
        self.new_pop.connect("show", lambda *_: self._fill_new_menu())
        self.new_btn.set_popover(self.new_pop)
        header.pack_start(self.new_btn)

        menu = Gio.Menu()
        sec = Gio.Menu()
        sec.append("Cửa sổ mới", "app.new-window")
        sec.append("Tìm trong terminal", "win.find")
        sec.append("Kết nối nhanh", "win.quick-connect")
        menu.append_section(None, sec)
        sec = Gio.Menu()
        sec.append("Cài đặt", "app.preferences")
        sec.append("Phím tắt", "win.show-help-overlay")
        sec.append("Giới thiệu TermDeck", "app.about")
        menu.append_section(None, sec)
        mb = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu chính",
                            primary=True)
        header.pack_end(mb)
        self.panel_btn = Gtk.ToggleButton(icon_name="sidebar-show-right-symbolic",
                                          tooltip_text="Panel công cụ (F9)")
        self.panel_btn.connect("toggled", lambda b: self._set_panel_visible(b.get_active()))
        header.pack_end(self.panel_btn)
        self.alert_btn = Gtk.Button()
        self.alert_btn.add_css_class("flat")
        self.alert_lbl = Gtk.Label()
        self.alert_lbl.add_css_class("alert-pill")
        self.alert_btn.set_child(self.alert_lbl)
        self.alert_btn.set_visible(False)
        self.alert_btn.connect("clicked", lambda *_: self._alert_clicked())
        g = Gtk.GestureClick(button=3)
        g.connect("pressed", lambda *_: self._alert_mute())
        self.alert_btn.add_controller(g)
        header.pack_end(self.alert_btn)

        # ---------------------------------------------------------- panels
        self.monitor = MonitorPanel(self)
        self.disk = DiskPanel(self)
        self.cleaner = CleanerPanel(self)
        self.files = FilesPanel(self)
        self.panel_stack = Adw.ViewStack(vexpand=True)
        for key, title, icon in PANELS:
            self.panel_stack.add_titled_with_icon(getattr(self, key), key, title, icon)
        switcher = Adw.ViewSwitcher(stack=self.panel_stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        self.panel_switcher = switcher
        bar = Gtk.CenterBox(center_widget=switcher)
        bar.add_css_class("toolbar")
        self.side = Adw.ToolbarView()
        self.side.add_css_class("side-panel")
        self.side.add_top_bar(bar)
        self.side.set_content(self.panel_stack)

        self.term_box = Gtk.Box(hexpand=True, vexpand=True)
        self.term_box.append(self.tab_view)
        self.tab_view.set_hexpand(True)
        self.tab_view.set_vexpand(True)

        self.inner = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, wide_handle=False)
        self.inner.set_start_child(self.term_box)
        self.inner.set_end_child(self.side)
        self.inner.set_resize_end_child(False)
        self.inner.set_shrink_end_child(False)
        self.inner.set_shrink_start_child(False)
        self.inner.connect("notify::position", lambda *_: GLib.idle_add(lambda: (self._fit_switcher(), False)[1]))

        from termdeck.ui.tab_list import LeftSidebar
        self.hosts_list = HostsSidebar(self)
        # left column: vertical tab list + saved hosts (F8 shows/hides it)
        self.hosts = LeftSidebar(self, self.hosts_list)
        self.outer = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.outer.set_start_child(self.hosts)
        self.outer.set_end_child(self.inner)
        self.outer.set_resize_start_child(False)
        self.outer.set_shrink_start_child(False)

        self.statusbar = StatusBar(self.show_panel)
        self.toast_overlay = Adw.ToastOverlay(child=self.outer)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.add_top_bar(self.tab_bar)        # hidden by autohide while there is one tab
        view.set_content(self.toast_overlay)
        view.add_bottom_bar(self.statusbar)
        self.toolbar_view = view
        self.set_content(view)

        self._install_actions()
        self.apply_config()
        # "auto" terminal colours follow light/dark changes
        Adw.StyleManager.get_default().connect(
            "notify::dark", lambda *_: [p.apply_settings() for p in self.all_panes()])
        app.config.connect(self._on_config)
        self._unsub_sample = app.bus.subscribe("sample", self._on_sample)
        self.panel_stack.set_visible_child_name(
            self._prev_panel if self._prev_panel in {k for k, *_ in PANELS} else "monitor")
        self.panel_stack.connect("notify::visible-child-name",
                                 lambda st, _p: self._panel_selected(st.get_visible_child_name()))
        self._panel_selected(self.panel_stack.get_visible_child_name())
        self.panel_btn.set_active(st.get("panel_visible", True))
        self._set_panel_visible(st.get("panel_visible", True))
        self.hosts_btn.set_active(st.get("left_visible", True))
        self._set_hosts_visible(st.get("left_visible", True))
        GLib.idle_add(self._restore_positions)
        self.connect("close-request", self._on_close_request)
        self.connect("notify::default-width", lambda *_: self._auto_layout())
        self._tick_id = GLib.timeout_add(1000, self._tick)
        self.new_tab()

    # ================================================================ layout
    def _restore_positions(self):
        w = self.get_width() or self.state.data["width"]
        if w <= 0:
            return True
        self.inner.set_position(max(300, w - self.state.data["panel_width"] -
                                    (self.state.data["hosts_width"] if self.hosts.get_visible() else 0)))
        self.outer.set_position(self.state.data["hosts_width"])
        return False

    def apply_config(self):
        cfg = self.app.config
        self.app.theme.apply()
        self.toolbar_view.set_reveal_bottom_bars(cfg.get("appearance", "show_statusbar"))
        vertical = cfg.get("appearance", "tab_layout") == "vertical"
        self.tab_bar.set_visible(not vertical)
        self.hosts.set_mode(vertical)
        self.hosts_btn.set_tooltip_text("Danh sách tab và host (F8)" if vertical else "Danh sách host (F8)")
        self._auto_layout()

    def _auto_layout(self):
        bottom = self.app.config.get("appearance", "panel_position") == "bottom" or \
            (0 < self.get_width() < 900)
        orient = Gtk.Orientation.VERTICAL if bottom else Gtk.Orientation.HORIZONTAL
        if self.inner.get_orientation() != orient:
            self.inner.set_orientation(orient)
            if bottom:
                self.side.add_css_class("bottom")
                GLib.idle_add(lambda: (self.inner.set_position(max(200, self.inner.get_height() - 320)), False)[1])
            else:
                self.side.remove_css_class("bottom")
                GLib.idle_add(self._restore_positions)

    def _on_config(self, section, key, value):
        if section == "appearance" and key in ("font", "font_size", "palette", "theme", "color_scheme"):
            for p in self.all_panes():
                p.apply_settings()
        elif section == "terminal" and key in ("scrollback", "inline_ime"):
            for p in self.all_panes():
                p.apply_settings()
        elif section == "monitor" and key == "interval":
            self.app.sampler.interval = float(value)
        elif section == "ssh" and key == "parallel":
            self.app.transfers.parallel = int(value)
        self.apply_config()

    def _set_panel_visible(self, visible: bool):
        self.side.set_visible(visible)
        self.state.data["panel_visible"] = visible
        self.app.sampler.set_active(visible and self.panel_stack.get_visible_child_name() == "monitor")
        if visible and self.panel_stack.get_visible_child_name() == "monitor" and self.app.sampler.latest:
            GLib.idle_add(lambda: (self.monitor.update(self.app.sampler.latest), False)[1])

    def _set_hosts_visible(self, visible: bool):
        # keep the side panel's width; the terminal gives or takes the space
        panel_w = None
        if self.side.get_visible() and self.inner.get_orientation() == Gtk.Orientation.HORIZONTAL \
                and self.inner.get_width() > 0:
            panel_w = self.inner.get_width() - self.inner.get_position()
        self.hosts.set_visible(visible)
        if panel_w is not None:
            def fix():
                w = self.inner.get_width()
                if w > 0:
                    self.inner.set_position(max(200, w - panel_w))
                return False
            GLib.idle_add(fix)
        self.state.data["left_visible"] = visible
        if visible:
            self.hosts_list.rebuild()

    def _auto_panel(self, key):
        self._auto_switch = True
        try:
            self.panel_stack.set_visible_child_name(key)
        finally:
            self._auto_switch = False

    def _panel_selected(self, key):
        if not self._auto_switch:
            pane = self.active_pane()
            if key == "files":
                self._want_files = True
            elif pane is not None and pane.ssh and pane.ssh.ready:
                self._want_files = False
        self.state.data["panel_page"] = key
        if key != "files":
            self._prev_panel = key
        self.app.sampler.set_active(self.side.get_visible() and key == "monitor")
        if key == "monitor" and self.app.sampler.latest:
            GLib.idle_add(lambda: (self.monitor.update(self.app.sampler.latest), False)[1])
        if key == "cleaner" and self.cleaner.stack.get_visible_child_name() == "idle":
            self.cleaner.idle.refresh_if_stale()

    def show_panel(self, key: str):
        if not self.panel_btn.get_active():
            self.panel_btn.set_active(True)
        self.panel_stack.set_visible_child_name(key)

    # ================================================================ tabs
    def all_panes(self) -> list[TerminalPane]:
        out = []
        for i in range(self.tab_view.get_n_pages()):
            out += self.tab_view.get_nth_page(i).get_child().panes()
        return out

    def active_content(self) -> TabContent | None:
        page = self.tab_view.get_selected_page()
        return page.get_child() if page else None

    def active_pane(self) -> TerminalPane | None:
        c = self.active_content()
        return c.active if c else None

    def page_of(self, pane) -> Adw.TabPage | None:
        for i in range(self.tab_view.get_n_pages()):
            page = self.tab_view.get_nth_page(i)
            if pane in page.get_child().panes():
                return page
        return None

    def tab_title_of(self, pane) -> str:
        page = self.page_of(pane)
        return page.get_title() if page else ""

    def _make_pane(self, cwd=None, autorun=None, host=None) -> TerminalPane:
        pane = TerminalPane(self.app, cwd=cwd, autorun=autorun)
        if host is not None:
            pane.host_id = host.id
            pane.custom_title = host.label
            pane.host_color = host.color
        pane.connect("title-changed", self._on_pane_title)
        pane.connect("exited", self._on_pane_exited)
        pane.connect("focused", self._on_pane_focused)
        pane.connect("files-dropped", lambda p, files: self.files.upload(files, self.files.remote_dir()))
        return pane

    def new_tab(self, cwd: str | None = None, autorun: str | None = None, host=None) -> TerminalPane:
        if cwd is None:
            cur = self.active_pane()
            cwd = cur.cwd() if cur else None
        pane = self._make_pane(cwd, autorun, host)
        content = TabContent(pane)
        page = self.tab_view.append(content)
        self._update_page(page)
        self.tab_view.set_selected_page(page)
        GLib.idle_add(lambda: (pane.term.grab_focus(), False)[1])
        return pane

    def split(self, vertical: bool, autorun: str | None = None, host=None) -> TerminalPane | None:
        content = self.active_content()
        if not content:
            return None
        cur = content.active
        pane = self._make_pane(cur.cwd() if cur else None, autorun, host)
        content.split(cur, pane, vertical)
        self._update_page(self.tab_view.get_selected_page())
        return pane

    def _on_pane_title(self, pane):
        page = self.page_of(pane)
        if page:
            self._update_page(page)
        if pane is self.active_pane():
            self.files.set_pane(pane)
            self._update_files_availability()

    def _update_page(self, page):
        content = page.get_child()
        pane = content.active or (content.panes() or [None])[0]
        if pane is None:
            return
        title = pane.title()
        page.set_title(title)
        tip = pane.cwd() or ""
        if pane.ssh:
            tip = f"{pane.ssh.user}@{pane.ssh.hostname}:{pane.ssh.port}"
        page.set_tooltip(GLib.markup_escape_text(tip))
        if page is self.tab_view.get_selected_page():
            self._update_title(pane)
        if pane.ssh and pane.ssh.ready:
            page.set_icon(dot_icon(getattr(pane, "host_color", None) or "#2ec27e"))
        elif pane.ssh:
            page.set_icon(dot_icon("#e5a50a"))
        else:
            page.set_icon(None)

    def _on_pane_exited(self, pane, status):
        page = self.page_of(pane)
        if not page:
            return
        content = page.get_child()
        if content.remove_pane(pane):
            self._force_close = True
            self.tab_view.close_page(page)
        else:
            self._update_page(page)

    def _on_pane_focused(self, pane):
        page = self.page_of(pane)
        if page:
            page.get_child().active = pane
            page.set_needs_attention(False)
            self._update_page(page)
        if pane is self.active_pane():
            self.files.set_pane(pane)
            self._update_files_availability()

    def _on_page_changed(self, *_):
        page = self.tab_view.get_selected_page()
        if page is None:
            return
        page.set_needs_attention(False)
        pane = page.get_child().active
        self._update_title(pane)
        self.files.set_pane(pane)
        self._update_files_availability()
        if pane:
            GLib.idle_add(lambda: (pane.term.grab_focus(), False)[1])

    def _update_title(self, pane):
        """Header shows the current tab: what runs in it, and where."""
        if pane is None:
            return
        self.win_title.set_title(pane.title() or "TermDeck")
        if pane.ssh:
            sub = f"{pane.ssh.user}@{pane.ssh.hostname}"
        else:
            from termdeck.monitor.describe import short_path
            sub = short_path(pane.cwd() or "")
        self.win_title.set_subtitle(sub if sub != self.win_title.get_title() else "")
        self.set_title(f"{pane.title()} — TermDeck" if pane.title() else "TermDeck")

    def _update_files_availability(self):
        pane = self.active_pane()
        ssh = bool(pane and pane.ssh and pane.ssh.ready) or bool(self.files.conn and self.files.conn.key.startswith("manual:"))
        cur = self.panel_stack.get_visible_child_name()
        tab_ssh = bool(pane and pane.ssh and pane.ssh.ready)
        if tab_ssh and self._want_files and cur != "files" and self.side.get_visible():
            self._auto_panel("files")
        elif not ssh and cur == "files" and not getattr(self, "_files_forced", False):
            self._auto_panel(self._prev_panel)
        if tab_ssh:
            self.files.follow_tick(pane)          # jump to this tab's folder right away
        if pane and pane.ssh:
            self.statusbar.set_ssh(f"ssh {pane.ssh.user}@{pane.ssh.hostname}")
        else:
            self.statusbar.set_ssh("")

    def _on_close_page(self, view, page):
        if getattr(self, "_force_close", False):
            self._force_close = False
            view.close_page_finish(page, True)
            return True
        running = [p.foreground_process() for p in page.get_child().panes()]
        running = [r for r in running if r]
        if running:
            names = ", ".join(sorted({r[1] for r in running}))

            def resp(r):
                view.close_page_finish(page, r == "ok")
            dialogs.alert(self, "Đóng tab đang chạy lệnh?", f"Đang chạy: {names}. Đóng tab sẽ dừng tiến trình này.",
                          [("cancel", "Huỷ", ""), ("ok", "Đóng tab", "destructive")], resp)
        else:
            view.close_page_finish(page, True)
        return True

    def _on_page_detached(self, view, page, pos):
        if view.get_n_pages() == 0:
            self.close()

    def _tab_menu_model(self):
        m = Gio.Menu()
        m.append("Đổi tên…", "tab.rename")
        m.append("Nhân đôi", "tab.duplicate")
        s = Gio.Menu()
        s.append("Chia ngang", "tab.split-h")
        s.append("Chia dọc", "tab.split-v")
        m.append_section(None, s)
        c = Gio.Menu()
        c.append("Đóng các tab khác", "tab.close-others")
        c.append("Đóng tab", "tab.close")
        m.append_section(None, c)
        return m

    def _on_setup_menu(self, view, page):
        self._menu_page = page

    def _install_actions(self):
        tab = Gio.SimpleActionGroup()

        def act(name, cb):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda *_: cb())
            tab.add_action(a)
        act("rename", self._rename_tab)
        act("duplicate", lambda: self._menu_page and self.new_tab(self._menu_page.get_child().active.cwd()))
        act("split-h", lambda: (self.tab_view.set_selected_page(self._menu_page), self.split(False)))
        act("split-v", lambda: (self.tab_view.set_selected_page(self._menu_page), self.split(True)))
        act("close-others", lambda: self.tab_view.close_other_pages(self._menu_page))
        act("close", lambda: self.tab_view.close_page(self._menu_page))
        self.insert_action_group("tab", tab)

        win_actions = {
            "new-tab": lambda: self.new_tab(),
            "close-tab": lambda: self.tab_view.get_selected_page() and self.tab_view.close_page(self.tab_view.get_selected_page()),
            "prev-tab": lambda: self.tab_view.select_previous_page() or self._wrap_tab(-1),
            "next-tab": lambda: self.tab_view.select_next_page() or self._wrap_tab(1),
            "split-h": lambda: self.split(False),
            "split-v": lambda: self.split(True),
            "copy": lambda: self.active_pane() and self.active_pane().copy(),
            "paste": lambda: self.active_pane() and self.active_pane().paste(),
            "find": lambda: self.active_pane() and self.active_pane().show_search(),
            "zoom-in": lambda: self.active_pane() and self.active_pane().zoom(1),
            "zoom-out": lambda: self.active_pane() and self.active_pane().zoom(-1),
            "zoom-reset": lambda: self.active_pane() and self.active_pane().zoom(0),
            "toggle-hosts": lambda: self.hosts_btn.set_active(not self.hosts_btn.get_active()),
            "quick-connect": lambda: QuickConnect(self).present(self),
            "toggle-panel": lambda: self.panel_btn.set_active(not self.panel_btn.get_active()),
            "upload": lambda: self.files.conn and self.files.pick_upload(False),
            "fullscreen": lambda: self.unfullscreen() if self.is_fullscreen() else self.fullscreen(),
            "focus-left": lambda: self._focus_dir("left"),
            "focus-right": lambda: self._focus_dir("right"),
            "focus-up": lambda: self._focus_dir("up"),
            "focus-down": lambda: self._focus_dir("down"),
        }
        for i in range(1, 10):
            win_actions[f"tab-{i}"] = (lambda n=i: self._goto_tab(n))
        for i, (key, _t, _i) in enumerate(PANELS, 1):
            win_actions[f"panel-{i}"] = (lambda k=key: self.show_panel(k))
        for name, cb in win_actions.items():
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, cb=cb: cb())
            self.add_action(a)

    def _wrap_tab(self, d):
        n = self.tab_view.get_n_pages()
        if n:
            self.tab_view.set_selected_page(self.tab_view.get_nth_page(0 if d > 0 else n - 1))

    def _goto_tab(self, n):
        if n <= self.tab_view.get_n_pages():
            self.tab_view.set_selected_page(self.tab_view.get_nth_page(n - 1))

    def _focus_dir(self, d):
        c = self.active_content()
        if c and c.active:
            nb = c.neighbour(c.active, d)
            if nb:
                nb.term.grab_focus()

    def _rename_tab(self):
        page = getattr(self, "_menu_page", None) or self.tab_view.get_selected_page()
        if not page:
            return
        pane = page.get_child().active
        entry = Gtk.Entry(text=page.get_title(), activates_default=True)

        def done(r):
            if r == "ok":
                pane.custom_title = entry.get_text().strip() or None
                self._update_page(page)
        dialogs.alert(self, "Đổi tên tab", "Để trống để dùng lại tên tự động.",
                      [("cancel", "Huỷ", ""), ("ok", "Đổi tên", "suggested")], done, extra=entry, default="ok")

    def _fill_new_menu(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        def add(text, cb):
            b = Gtk.Button()
            b.set_child(Gtk.Label(label=text, xalign=0))
            b.add_css_class("flat")
            b.connect("clicked", lambda *_: (self.new_pop.popdown(), cb()))
            box.append(b)
        add("Mở tại thư mục home", lambda: self.new_tab(cwd=os.path.expanduser("~")))
        recent = self.app.hosts.recent(8)
        hosts = [h for h, _ in recent] or self.app.hosts.hosts[:8]
        if hosts:
            box.append(Gtk.Separator())
            for h in hosts:
                add(f"SSH: {h.label}", lambda h=h: self.connect_host(h, force_new=True))
        self.new_pop.set_child(box)

    def show_terminal_menu(self, pane, x, y):
        has_sel = pane.term.get_has_selection()
        items = [
            ("Sao chép", pane.copy if has_sel else None),
            ("Dán", pane.paste),
            ("", None),
            ("Chia ngang", lambda: self.split(False)),
            ("Chia dọc", lambda: self.split(True)),
            ("Tìm…", pane.show_search),
            ("", None),
            ("Mở thư mục này trong Files", lambda: pane.cwd() and Gtk.FileLauncher.new(
                Gio.File.new_for_path(pane.cwd())).launch(self, None, None, None)),
        ]
        if pane.ssh and pane.ssh.ready:
            items.append(("Mở panel Files của host này", lambda: self.show_panel("files")))
        popover_menu(pane.term, items, x, y)

    # ================================================================ periodic
    def _fit_switcher(self):
        """Icon-over-label switcher when the panel is too narrow for labels beside icons."""
        w = self.side.get_width()
        if w <= 0:
            return
        want = Adw.ViewSwitcherPolicy.WIDE if w >= 440 else Adw.ViewSwitcherPolicy.NARROW
        self.monitor.fit_width(w)
        if self.panel_switcher.get_policy() != want:
            self.panel_switcher.set_policy(want)

    def _tick(self):
        self._fit_switcher()
        if self.hosts.get_visible():
            self.hosts.tabs.refresh()
        panes = self.all_panes()
        active = self.active_pane()
        # long command notifications
        cfg = self.app.config
        for p in panes:
            r = p.track_command()
            if r and cfg.get("terminal", "notify_long_commands"):
                name, dur = r
                if dur >= cfg.get("terminal", "long_command_seconds") and \
                        (p is not active or not self.is_active()):
                    page = self.page_of(p)
                    if page:
                        page.set_needs_attention(True)
                    self.notify("Lệnh đã chạy xong", f"{name} ({int(dur)} giây)")
        if active:
            self.files.follow_tick(active)
        if not self._watch_busy and panes:
            self._watch_busy = True
            jobs = [(p, p.pty_fd, p.pid) for p in panes if p.pid > 0 and p.pty_fd >= 0]
            import threading

            def work():
                results = []
                for p, fd, pid in jobs:
                    try:
                        results.append((p, p_watch(p).poll(fd, pid)))
                    except Exception:
                        results.append((p, None))
                GLib.idle_add(self._watch_done, results)
            threading.Thread(target=work, daemon=True).start()
        return True

    def _watch_done(self, results):
        self._watch_busy = False
        cfg = self.app.config
        for pane, target in results:
            was_ready = bool(pane.ssh and pane.ssh.ready)
            pane.set_ssh(target)
            now_ready = bool(target and target.ready)
            if now_ready and not was_ready:
                self._on_ssh_ready(pane, target)
            if pane is self.active_pane():
                self.files.set_pane(pane)
        self._update_files_availability()
        if self.hosts.get_visible():
            sig = tuple(sorted((p.ssh.key if p.ssh and p.ssh.ready else "") for p in self.all_panes()))
            if sig != getattr(self, "_hosts_sig", None):
                self._hosts_sig = sig
                self.hosts_list.rebuild()
        return False

    def _on_ssh_ready(self, pane, target):
        cfg = self.app.config
        store = self.app.hosts
        if pane.host_id:
            store.touch(pane.host_id)
        else:
            h = store.find_matching(target.user, target.hostname, target.port, target.alias)
            if h:
                store.touch(h.id)
                pane.host_color = h.color
            elif cfg.get("ssh", "capture_typed_hosts"):
                entry = store.capture(target.user, target.hostname, target.port, target.alias,
                                      target.proxyjump, target.identity)
                if entry and cfg.get("ssh", "ask_save_host"):
                    from termdeck.ui.host_editor import ask_save_host
                    ask_save_host(self, entry)
        if pane is self.active_pane() and cfg.get("ssh", "auto_open_files"):
            self._want_files = True
            if not self.panel_btn.get_active():
                self.panel_btn.set_active(True)
            self._auto_panel("files")
        page = self.page_of(pane)
        if page:
            self._update_page(page)

    # ================================================================ samples & alerts
    def _on_sample(self, snap):
        self.statusbar.update(snap)
        if self.side.get_visible() and self.panel_stack.get_visible_child_name() == "monitor":
            self.monitor.update(snap)
        self._check_alerts(snap)

    def _check_alerts(self, snap):
        cfg = self.app.config
        ram_lim = cfg.get("monitor", "alert_ram_gb") * 1024 ** 3
        cpu_lim = cfg.get("monitor", "alert_cpu_percent")
        cpu_secs = cfg.get("monitor", "alert_cpu_seconds")
        now = time.time()
        alert = None
        for p in snap.procs.values():
            if p.name in self.muted_alerts:
                continue
            if p.cpu > cpu_lim:
                self.cpu_over.setdefault(p.pid, now)
            else:
                self.cpu_over.pop(p.pid, None)
            if p.mem > ram_lim and (alert is None or p.mem > alert[2]):
                alert = (p, f"{p.name} {human_size(p.mem)} RAM", p.mem)
        for pid, since in list(self.cpu_over.items()):
            if pid not in snap.procs:
                del self.cpu_over[pid]
            elif now - since >= cpu_secs and alert is None:
                p = snap.procs[pid]
                alert = (p, f"{p.name} {p.cpu:.0f}% CPU", 0)
        free_pct = 100 - (snap.root_used / snap.root_total * 100 if snap.root_total else 0)
        if alert is None and free_pct < cfg.get("monitor", "alert_disk_free_percent") and "disk" not in self.muted_alerts:
            alert = (None, f"Ổ / còn {free_pct:.0f}%", 0)
        if alert:
            self.alert_lbl.set_label("⚠ " + alert[1])
            self.alert_btn.set_tooltip_text("Bấm để xem · chuột phải: tắt cảnh báo cho mục này")
            self._alert_proc = alert[0]
            self.alert_btn.set_visible(True)
        else:
            self.alert_btn.set_visible(False)

    def _alert_clicked(self):
        p = getattr(self, "_alert_proc", None)
        if p is None:
            self.show_panel("disk")
            return
        self.show_panel("monitor")
        self.monitor.select_pid(p.pid)

    def _alert_mute(self):
        p = getattr(self, "_alert_proc", None)
        self.muted_alerts.add(p.name if p else "disk")
        self.alert_btn.set_visible(False)
        self.toast(f"Đã tắt cảnh báo cho {p.name if p else 'ổ đĩa'} trong phiên này")

    # ================================================================ hosts
    def host_connected(self, h) -> bool:
        return self._tab_for_host(h) is not None

    def _tab_for_host(self, h):
        for p in self.all_panes():
            if not (p.ssh and p.ssh.ready):
                continue
            if p.host_id == h.id:
                return p
            if self.app.hosts.find_matching(p.ssh.user, p.ssh.hostname, p.ssh.port, p.ssh.alias) is h:
                return p
        return None

    def connect_host(self, h, force_new: bool = False, split: bool = False, files_only: bool = False):
        if h is None:
            return
        store = self.app.hosts
        if files_only:
            ticket = self._ticket_for(h)
            info = {"user": h.user, "hostname": h.address, "port": h.port, "alias": h.label}
            self.files.connect_background(store.ssh_argv(h), h.label, info, ticket)
            store.touch(h.id)
            return
        existing = self._tab_for_host(h)
        if existing and not force_new and not split and \
                self.app.config.get("ssh", "click_connected") == "switch" and not self.ctrl_held():
            page = self.page_of(existing)
            self.tab_view.set_selected_page(page)
            existing.term.grab_focus()
            return
        ticket = self._ticket_for(h)
        from termdeck import paths
        line = store.shell_command(h, str(paths.data_file("termdeck-askpass")) if ticket else None, ticket)
        if split:
            self.split(False, autorun=line, host=h)
        else:
            self.new_tab(cwd=os.path.expanduser("~"), autorun=line, host=h)
        store.touch(h.id)

    def _ticket_for(self, h) -> str | None:
        from termdeck.ssh import askpass
        if h.save_secret and self.app.hosts.has_secret(h):
            return askpass.create_ticket(h.id)
        return None

    def connect_direct(self, text: str, split=False, files_only=False):
        from termdeck.ssh.hosts import parse_target
        user, host, port = parse_target(text)
        if not host:
            return
        argv = (["-p", str(port)] if port else []) + [f"{user}@{host}" if user else host]
        if files_only:
            self.files.connect_background(argv, text, {"user": user, "hostname": host,
                                                       "port": port or 22, "alias": host})
            return
        line = "ssh " + " ".join(shlex.quote(a) for a in argv)
        if split:
            self.split(False, autorun=line)
        else:
            self.new_tab(cwd=os.path.expanduser("~"), autorun=line)

    def edit_host(self, h):
        from termdeck.ui.host_editor import HostEditor
        HostEditor(self, h).present(self)

    # ================================================================ misc
    def ctrl_held(self) -> bool:
        seat = Gdk.Display.get_default().get_default_seat()
        kb = seat.get_keyboard() if seat else None
        return bool(kb and kb.get_modifier_state() & Gdk.ModifierType.CONTROL_MASK)

    def toast(self, text: str):
        self.toast_overlay.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    def notify(self, title: str, body: str):
        n = Gio.Notification.new(title)
        n.set_body(body)
        self.app.send_notification(None, n)

    def show_process_details(self, proc):
        from termdeck.ui.process_details import ProcessDetails
        ProcessDetails(self, proc).present()

    def files_remote_dir(self, pane):
        return self.files.remote_dir() if self.files.pane is pane else None

    def _on_close_request(self, *_):
        left = self.app.transfers.active_count()
        if left and not getattr(self, "_really_close", False):
            def resp(r):
                if r == "quit":
                    for j in list(self.app.transfers.jobs):
                        if j.active:
                            self.app.transfers.cancel(j)
                    self._really_close = True
                    self.close()
            dialogs.alert(self, "Đang truyền file", f"Còn {left} mục đang truyền. Thoát sẽ huỷ chúng.",
                          [("cancel", "Ở lại", ""), ("quit", "Thoát và huỷ", "destructive")], resp)
            return True
        st = self.state.data
        st["maximized"] = self.is_maximized()
        if not self.is_maximized():
            st["width"], st["height"] = self.get_width(), self.get_height()
        if self.side.get_visible() and self.inner.get_orientation() == Gtk.Orientation.HORIZONTAL:
            st["panel_width"] = max(360, min(640, self.inner.get_width() - self.inner.get_position()))
        if self.hosts.get_visible():
            st["hosts_width"] = max(220, min(360, self.outer.get_position()))
        self.state.save()
        GLib.source_remove(self._tick_id)
        self._unsub_sample()
        return False


_watchers: dict = {}


def p_watch(pane):
    from termdeck.terminal.ssh_watcher import SshWatcher
    w = _watchers.get(id(pane))
    if w is None:
        w = _watchers[id(pane)] = SshWatcher()
    return w
