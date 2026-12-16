"""Vertical tab list on the left (like Warp): one row per tab with what runs in
it and where (folder + git branch, or user@host for SSH)."""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango  # noqa: E402


def git_branch(path: str) -> str:
    """Branch of the git work tree containing `path`, without running git."""
    d = path
    for _ in range(40):
        head = os.path.join(d, ".git", "HEAD")
        try:
            if os.path.isfile(os.path.join(d, ".git")):          # worktree / submodule
                with open(os.path.join(d, ".git")) as f:
                    gd = f.read().split("gitdir:", 1)[-1].strip()
                head = os.path.join(d, gd, "HEAD") if not os.path.isabs(gd) else os.path.join(gd, "HEAD")
            with open(head) as f:
                ref = f.read().strip()
            return ref[16:] if ref.startswith("ref: refs/heads/") else ref[:7]
        except OSError:
            pass
        parent = os.path.dirname(d)
        if parent == d:
            return ""
        d = parent
    return ""


def describe_page(window, page) -> tuple[str, str, str, bool]:
    """(icon, title, subtitle, is_ssh) for a tab."""
    from termdeck.monitor.describe import short_path
    content = page.get_child()
    pane = getattr(content, "active", None)
    title = page.get_title() or "Terminal"
    if pane is None:
        return "utilities-terminal-symbolic", title, "", False
    if pane.ssh:
        where = pane.osc7_remote_dir() or ""
        sub = f"{pane.ssh.user}@{pane.ssh.hostname}" + (f" · {short_path(where)}" if where else "")
        return "network-server-symbolic", title, sub, True
    cwd = pane.cwd() or ""
    br = git_branch(cwd) if cwd else ""
    sub = short_path(cwd) + (f" · {br}" if br else "")
    n = len(content.panes()) if hasattr(content, "panes") else 1
    if n > 1:
        sub = f"{n} ô · {sub}"
    return "utilities-terminal-symbolic", title, sub, False


class TabRow(Gtk.ListBoxRow):
    def __init__(self, list_, page):
        super().__init__()
        self.page = page
        self.add_css_class("tab-row")
        box = Gtk.Box(spacing=10, margin_start=8, margin_end=4, margin_top=7, margin_bottom=7)
        self.icon = Gtk.Image(icon_name="utilities-terminal-symbolic", valign=Gtk.Align.CENTER)
        self.icon.add_css_class("tab-icon")
        box.append(self.icon)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.title.add_css_class("tab-title")
        self.sub = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.sub.add_css_class("caption")
        self.sub.add_css_class("dim-label")
        col.append(self.title)
        col.append(self.sub)
        box.append(col)
        self.dot = Gtk.Box(valign=Gtk.Align.CENTER)
        self.dot.add_css_class("tab-activity")
        self.dot.set_visible(False)
        box.append(self.dot)
        close = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER,
                           tooltip_text="Đóng tab", css_classes=["flat", "circular", "tab-close"])
        close.update_property([Gtk.AccessibleProperty.LABEL], ["Đóng tab"])
        close.connect("clicked", lambda *_: list_.window.tab_view.close_page(self.page))
        box.append(close)
        self.set_child(box)
        mid = Gtk.GestureClick(button=2)                 # middle click closes, like a tab bar
        mid.connect("pressed", lambda *_: list_.window.tab_view.close_page(self.page))
        self.add_controller(mid)
        self.key = ""

    def update(self, window):
        icon, title, sub, ssh = describe_page(window, self.page)
        key = f"{icon}|{title}|{sub}|{self.page.get_needs_attention()}"
        if key == self.key:
            return
        self.key = key
        self.icon.set_from_icon_name(icon)
        self.icon.remove_css_class("ssh") if not ssh else self.icon.add_css_class("ssh")
        self.title.set_label(title)
        self.sub.set_label(sub)
        self.sub.set_visible(bool(sub) and sub != title)
        self.set_tooltip_text(f"{title}\n{sub}" if sub else title)
        self.dot.set_visible(self.page.get_needs_attention())


class TabList(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("tab-list")
        self.window = window
        view = window.tab_view

        head = Gtk.Box(spacing=4, margin_start=8, margin_end=6, margin_top=6, margin_bottom=4)
        self.search = Gtk.SearchEntry(placeholder_text="Tìm tab", hexpand=True)
        self.search.connect("search-changed", lambda *_: self.listbox.invalidate_filter())
        self.search.connect("activate", lambda *_: self._activate_first())
        head.append(self.search)
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Tab mới (Ctrl+Shift+T)",
                         css_classes=["flat"])
        add.update_property([Gtk.AccessibleProperty.LABEL], ["Tab mới"])
        add.connect("clicked", lambda *_: window.new_tab())
        head.append(add)
        self.append(head)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("navigation-sidebar")
        self.listbox.set_filter_func(self._filter)
        self.listbox.connect("row-selected", self._on_row_selected)
        self.append(Gtk.ScrolledWindow(child=self.listbox, vexpand=True,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))

        self.rows: dict[int, TabRow] = {}
        self._syncing = False
        view.connect("notify::n-pages", lambda *_: self.rebuild())
        view.connect("page-reordered", lambda *_: self.rebuild())
        view.connect("notify::selected-page", lambda *_: self._sync_selection())
        self.rebuild()

    # ------------------------------------------------------------------
    def rebuild(self):
        view = self.window.tab_view
        pages = [view.get_nth_page(i) for i in range(view.get_n_pages())]
        self._syncing = True
        try:
            while (child := self.listbox.get_first_child()) is not None:
                self.listbox.remove(child)
            old, self.rows = self.rows, {}
            for p in pages:
                row = old.get(id(p)) or TabRow(self, p)
                row.key = ""
                self.rows[id(p)] = row
                self.listbox.append(row)
                if row.page.__dict__.get("_td_hooked") is None:
                    p.connect("notify::title", lambda *_a, r=row: r.update(self.window))
                    p.connect("notify::needs-attention", lambda *_a, r=row: r.update(self.window))
                    row.page.__dict__["_td_hooked"] = True
                row.update(self.window)
        finally:
            self._syncing = False
        self._sync_selection()

    def refresh(self):
        """Called every second: cwd / branch / ssh state change without signals."""
        for row in self.rows.values():
            row.update(self.window)

    def _sync_selection(self):
        page = self.window.tab_view.get_selected_page()
        row = self.rows.get(id(page)) if page else None
        if row is not None and self.listbox.get_selected_row() is not row:
            self._syncing = True
            self.listbox.select_row(row)
            self._syncing = False

    def _on_row_selected(self, _lb, row):
        if self._syncing or row is None:
            return
        self.window.tab_view.set_selected_page(row.page)
        pane = self.window.active_pane()
        if pane is not None:
            pane.term.grab_focus()

    def _filter(self, row) -> bool:
        q = self.search.get_text().strip().lower()
        if not q:
            return True
        return q in (row.title.get_label() + " " + row.sub.get_label()).lower()

    def _activate_first(self):
        row = self.listbox.get_first_child()
        while row is not None and not (row.get_child_visible() and self._filter(row)):
            row = row.get_next_sibling()
        if row is not None:
            self.listbox.select_row(row)
            self._on_row_selected(None, row)


class LeftSidebar(Adw.Bin):
    """Tabs and saved hosts share the left column; a two-way switch picks one."""

    def __init__(self, window, hosts):
        super().__init__()
        self.add_css_class("left-sidebar")
        self.set_size_request(200, -1)
        self.tabs = TabList(window)
        self.hosts = hosts
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.stack.add_named(self.tabs, "tabs")
        self.stack.add_named(hosts, "hosts")

        sw = Gtk.Box(css_classes=["linked"], halign=Gtk.Align.FILL, homogeneous=True,
                     margin_start=8, margin_end=8, margin_top=8)
        self.tabs_btn = Gtk.ToggleButton(active=True)
        self.tabs_btn.set_child(Adw.ButtonContent(icon_name="utilities-terminal-symbolic", label="Tab"))
        self.hosts_btn = Gtk.ToggleButton(group=self.tabs_btn)
        self.hosts_btn.set_child(Adw.ButtonContent(icon_name="network-server-symbolic", label="Host"))
        self.tabs_btn.connect("toggled", lambda b: b.get_active() and self.stack.set_visible_child_name("tabs"))
        self.hosts_btn.connect("toggled", lambda b: b.get_active() and self.stack.set_visible_child_name("hosts"))
        sw.append(self.tabs_btn)
        sw.append(self.hosts_btn)
        self.switch = sw

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(sw)
        box.append(self.stack)
        self.set_child(box)
        self.set_mode(True)

    def set_mode(self, vertical_tabs: bool):
        self.switch.set_visible(vertical_tabs)
        if not vertical_tabs:
            self.stack.set_visible_child_name("hosts")
        else:
            (self.tabs_btn if self.stack.get_visible_child_name() != "hosts" else self.hosts_btn).set_active(True)
            self.stack.set_visible_child_name("tabs" if self.tabs_btn.get_active() else "hosts")

    def show(self, which: str):
        (self.tabs_btn if which == "tabs" else self.hosts_btn).set_active(True)
        self.stack.set_visible_child_name(which)
