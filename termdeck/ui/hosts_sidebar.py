"""Thanh Hosts (PLAN 10.6) and the quick-connect palette (10.7 B)."""

from __future__ import annotations

import time

from gi.repository import Adw, Gdk, GLib, Gtk

from termdeck.ssh.hosts import Host
from termdeck.ui import dialogs
from termdeck.ui.widgets import clear_children, dot, host_avatar, label, popover_menu, right_click


def ago(ts: float) -> str:
    d = time.time() - ts
    if d < 60:
        return "vừa xong"
    if d < 3600:
        return f"{int(d // 60)} phút trước"
    if d < 86400:
        return f"{int(d // 3600)} giờ trước"
    return f"{int(d // 86400)} ngày trước"


class HostsSidebar(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("hosts-sidebar")
        self.window = window
        self.store = window.app.hosts
        self.collapsed: set[str] = set()

        head = Gtk.Box(spacing=4, margin_start=10, margin_end=6, margin_top=6)
        head.append(label("Hosts", "heading"))
        head.append(Gtk.Box(hexpand=True))
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Thêm host")
        add.add_css_class("flat")
        add.connect("clicked", lambda *_: self.window.edit_host(None))
        head.append(add)
        menu = Gtk.MenuButton(icon_name="view-more-symbolic", tooltip_text="Nhập / xuất")
        menu.add_css_class("flat")
        mbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for text, cb in (("Nhập từ ~/.ssh/config…", self.import_ssh_config),
                         ("Nhập danh sách host (hosts.toml)…", self.import_file),
                         ("Xuất danh sách host…", self.export_file)):
            b = Gtk.Button(label=text)
            b.add_css_class("flat")
            b.get_child().set_xalign(0)
            b.connect("clicked", lambda *_a, cb=cb: (menu.get_popover().popdown(), cb()))
            mbox.append(b)
        menu.set_popover(Gtk.Popover(child=mbox))
        head.append(menu)
        self.append(head)

        self.search = Gtk.SearchEntry(placeholder_text="Tìm host", margin_start=8, margin_end=8,
                                      margin_top=4, margin_bottom=4)
        self.search.connect("search-changed", lambda *_: self.rebuild())
        self.search.connect("activate", self._search_activate)
        self.append(self.search)

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class("navigation-sidebar")
        self.list.connect("row-activated", self._activated)
        # empty state: icon + message + actions (HIG placeholder page)
        empty = Adw.StatusPage(icon_name="network-server-symbolic", title="Chưa có host",
                               description="Thêm host để lần sau bấm một lần là vào. "
                                           "Hoặc cứ gõ ssh như thường, host sẽ hiện ở mục Chưa lưu.")
        empty.add_css_class("compact")
        ebox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER)
        b1 = Gtk.Button(label="Thêm host", css_classes=["pill", "suggested-action"])
        b1.connect("clicked", lambda *_: self.window.edit_host(None))
        b2 = Gtk.Button(label="Nhập từ ~/.ssh/config", css_classes=["pill"])
        b2.connect("clicked", lambda *_: self.import_ssh_config())
        ebox.append(b1)
        ebox.append(b2)
        empty.set_child(ebox)
        self.body = Gtk.Stack(vexpand=True)
        self.body.add_named(Gtk.ScrolledWindow(child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER),
                            "list")
        self.body.add_named(empty, "empty")
        self.append(self.body)
        self.store.connect(lambda: GLib.idle_add(lambda: (self.rebuild(), False)[1]))
        self.rebuild()

    # ------------------------------------------------------------ build
    def _section(self, text: str, key: str | None = None, count: int | None = None):
        row = Gtk.ListBoxRow(activatable=key is not None, selectable=False)
        box = Gtk.Box(spacing=4)
        title = text + (f"  ·  {count}" if count is not None else "")
        lb = label(title, "caption-heading", "dim-label")
        lb.set_margin_top(10)
        lb.set_margin_bottom(2)
        box.append(lb)
        if key is not None:
            arrow = Gtk.Image(icon_name="pan-end-symbolic" if key in self.collapsed else "pan-down-symbolic")
            arrow.set_opacity(0.5)
            box.prepend(arrow)
            box.set_margin_start(4)
            row.kind = ("group", key)
            right_click(row, lambda x, y, k=key, r=row: self._group_menu(r, k, x, y))
        else:
            row.kind = ("title", text)
        row.set_child(box)
        self.list.append(row)

    def _host_row(self, h: Host, sub: str | None = None):
        row = Gtk.ListBoxRow()
        row.kind = ("host", h.id)
        box = Gtk.Box(spacing=8, margin_top=3, margin_bottom=3, margin_start=4, margin_end=4)
        box.append(host_avatar(h.initials(), h.color))
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        col.set_valign(Gtk.Align.CENTER)
        col.append(label(h.label, ellipsize=True))
        col.append(label(sub or h.target_string(), "dim", "tiny", ellipsize=True))
        box.append(col)
        if self.window.host_connected(h):
            box.append(dot())
        row.set_child(box)
        row.set_tooltip_text(f"{h.label}\n{self.store.copy_command(h)}\nBấm để kết nối · Ctrl+bấm: luôn mở tab mới")
        right_click(row, lambda x, y, r=row: self._host_menu(r, h, x, y))
        self.list.append(row)

    def _unsaved_row(self, u: dict):
        row = Gtk.ListBoxRow()
        row.kind = ("unsaved", u["key"])
        box = Gtk.Box(spacing=8, margin_top=3, margin_bottom=3, margin_start=4, margin_end=4)
        av = host_avatar((u.get("alias") or u["hostname"])[:2].upper(), "#77767b")
        box.append(av)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        col.append(label(u.get("alias") or u["hostname"], ellipsize=True))
        port = f":{u['port']}" if int(u["port"]) != 22 else ""
        col.append(label(f"{u['user']}@{u['hostname']}{port}", "dim", "tiny", ellipsize=True))
        box.append(col)
        save = Gtk.Button(label="Lưu", valign=Gtk.Align.CENTER)
        save.add_css_class("flat")
        save.connect("clicked", lambda *_: self._save_unsaved(u["key"]))
        box.append(save)
        row.set_child(box)
        row.set_tooltip_text("Bạn vừa SSH tới host này bằng lệnh gõ tay. Bấm Lưu để thêm vào danh sách.")
        right_click(row, lambda x, y, r=row: popover_menu(r, [
            ("Lưu", lambda: self._save_unsaved(u["key"])),
            ("Không hỏi lại host này", lambda: self.store.ignore(u["key"])),
            ("Bỏ khỏi danh sách", lambda: self.store.dismiss_unsaved(u["key"]))], x, y))
        self.list.append(row)

    def rebuild(self):
        clear_children(self.list)
        q = self.search.get_text().strip()
        if q:
            hits = self.store.search(q)
            self._section(f"Kết quả ({len(hits)})")
            self.body.set_visible_child_name("list")
            for h in hits:
                self._host_row(h)
            if not hits:
                row = Gtk.ListBoxRow()
                row.kind = ("direct", q)
                row.set_child(label(f"Kết nối thẳng tới \"{q}\"", "dim", "small"))
                self.list.append(row)
            return
        recent = self.store.recent()
        if recent:
            self._section("Gần đây")
            for h, ts in recent:
                self._host_row(h, f"{h.target_string()} · {ago(ts)}")
        for group, hosts in self.store.by_group():
            name = group or "Chưa phân nhóm"
            self._section(name, key=group, count=len(hosts))
            if group in self.collapsed:
                continue
            for h in hosts:
                self._host_row(h)
        unsaved = self.store.unsaved()
        if unsaved:
            self._section("Chưa lưu")
            for u in unsaved:
                self._unsaved_row(u)
        self.body.set_visible_child_name("list" if (self.store.hosts or unsaved) else "empty")

    # ------------------------------------------------------------ actions
    def _activated(self, _lb, row):
        kind, val = getattr(row, "kind", (None, None))
        if kind == "host":
            ctrl = self.window.ctrl_held()
            self.window.connect_host(self.store.get(val), force_new=ctrl)
        elif kind == "group":
            if val in self.collapsed:
                self.collapsed.discard(val)
            else:
                self.collapsed.add(val)
            self.rebuild()
        elif kind == "direct":
            self.window.connect_direct(val)

    def _search_activate(self, _e):
        q = self.search.get_text().strip()
        hits = self.store.search(q)
        if hits:
            self.window.connect_host(hits[0])
        elif q:
            self.window.connect_direct(q)

    def _save_unsaved(self, key):
        h = self.store.save_unsaved(key)
        if h:
            self.window.toast(f"Đã lưu {h.label}")

    def _host_menu(self, row, h: Host, x, y):
        popover_menu(row, [
            ("Kết nối", lambda: self.window.connect_host(h)),
            ("Kết nối ở tab chia đôi", lambda: self.window.connect_host(h, split=True)),
            ("Chỉ mở Files", lambda: self.window.connect_host(h, files_only=True)),
            ("", None),
            ("Sửa…", lambda: self.window.edit_host(h)),
            ("Nhân đôi", lambda: self.store.duplicate(h.id)),
            ("Sao chép lệnh ssh", lambda: (self.get_clipboard().set(self.store.copy_command(h)),
                                           self.window.toast("Đã sao chép lệnh ssh"))),
            ("", None),
            ("Xoá…", lambda: dialogs.confirm(
                self.window, f"Xoá host \"{h.label}\"?",
                "Host bị xoá khỏi danh sách; mật khẩu đã lưu (nếu có) cũng bị xoá khỏi Keyring.",
                "Xoá", lambda: self.store.remove(h.id))),
        ], x, y)

    def _group_menu(self, row, group, x, y):
        if not group:
            return

        def rename():
            entry = Gtk.Entry(text=group, activates_default=True)
            dialogs.alert(self.window, "Đổi tên nhóm", "", [("cancel", "Huỷ", ""), ("ok", "Đổi tên", "suggested")],
                          lambda r: self.store.rename_group(group, entry.get_text().strip())
                          if r == "ok" and entry.get_text().strip() else None, extra=entry, default="ok")
        hosts = [h for h in self.store.hosts if h.group == group]
        popover_menu(row, [
            ("Đổi tên nhóm…", rename),
            ("Kết nối tất cả", lambda: [self.window.connect_host(h, force_new=True) for h in hosts]),
            ("Xoá nhóm (giữ các host)", lambda: self.store.delete_group(group)),
        ], x, y)

    # ------------------------------------------------------- import/export
    def import_ssh_config(self):
        cands = self.store.import_candidates()
        if not cands:
            self.window.toast("Không có host mới trong ~/.ssh/config.")
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        checks = []
        for b in cands:
            desc = b.get("hostname", "")
            if b.get("user"):
                desc = f"{b['user']}@{desc}"
            cb = Gtk.CheckButton(label=f"{b['alias']}   {desc}", active=True)
            checks.append((cb, b["alias"]))
            box.append(cb)
        sc = Gtk.ScrolledWindow(child=box, max_content_height=300, propagate_natural_height=True)

        def go(r):
            if r != "ok":
                return
            added = self.store.import_ssh_config([a for cb, a in checks if cb.get_active()])
            self.window.toast(f"Đã nhập {len(added)} host")
        dialogs.alert(self.window, "Nhập từ ~/.ssh/config",
                      "Chọn host muốn đưa vào danh sách. App chỉ đọc file cấu hình, không ghi vào.",
                      [("cancel", "Huỷ", ""), ("ok", "Nhập", "suggested")], go, extra=sc, default="ok")

    def export_file(self):
        dlg = Gtk.FileDialog(title="Xuất danh sách host", initial_name="hosts.toml")

        def done(d, res):
            try:
                f = d.save_finish(res)
            except GLib.Error:
                return
            from pathlib import Path
            self.store.export_toml(Path(f.get_path()))
            self.window.toast("Đã xuất danh sách host (không kèm mật khẩu)")
        dlg.save(self.window, None, done)

    def import_file(self):
        dlg = Gtk.FileDialog(title="Nhập danh sách host")

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            from pathlib import Path
            try:
                n = self.store.import_toml(Path(f.get_path()))
                self.window.toast(f"Đã nhập {n} host")
            except Exception as e:
                self.window.toast(f"Không đọc được file: {e}")
        dlg.open(self.window, None, done)


class QuickConnect(Adw.Dialog):
    """Ctrl+Shift+K: type to filter, ↑↓ choose, ↵ connect, Ctrl+↵ split, Alt+↵ Files only."""

    def __init__(self, window):
        super().__init__(content_width=460, content_height=470, title="Kết nối nhanh")
        self.window = window
        self.store = window.app.hosts
        # header bar with title + close button, search under it, hint as bottom bar
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=6, margin_bottom=12,
                      margin_start=12, margin_end=12)
        self.entry = Gtk.SearchEntry(placeholder_text="Tên host, địa chỉ hoặc user@host:port")
        self.entry.connect("search-changed", lambda *_: self.fill())
        box.append(self.entry)
        self.list = Gtk.ListBox(valign=Gtk.Align.START)
        self.list.add_css_class("boxed-list")
        self.list.connect("row-activated", lambda _l, r: self.go(r, "connect"))
        empty = Adw.StatusPage(icon_name="network-server-symbolic", title="Chưa có host nào",
                               description="Gõ user@host để kết nối thẳng, hoặc thêm host "
                                           "để lần sau chỉ cần chọn.")
        empty.add_css_class("compact")
        add = Gtk.Button(label="Thêm host", css_classes=["pill"], halign=Gtk.Align.CENTER)
        add.connect("clicked", lambda *_: (self.close(), self.window.edit_host(None)))
        empty.set_child(add)
        self.body = Gtk.Stack(vexpand=True)
        self.body.add_named(Gtk.ScrolledWindow(child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER),
                            "list")
        self.body.add_named(empty, "empty")
        box.append(self.body)
        view.set_content(box)
        hint = label("↵ kết nối · Ctrl+↵ chia đôi · Alt+↵ chỉ mở Files", "dim-label", "caption",
                     xalign=0.5)
        hint.set_margin_bottom(10)
        view.add_bottom_bar(hint)
        self.set_child(view)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.fill()
        GLib.idle_add(lambda: (self.entry.grab_focus(), False)[1])

    def fill(self):
        clear_children(self.list)
        q = self.entry.get_text().strip()
        hosts = self.store.search(q) if q else [h for h, _ in self.store.recent(20)] + \
            [h for h in self.store.hosts if h.id not in {x.id for x, _ in self.store.recent(20)}]
        for h in hosts[:50]:
            row = Adw.ActionRow(title=GLib.markup_escape_text(h.label),
                                subtitle=GLib.markup_escape_text(h.target_string() + (f" · {h.group}" if h.group else "")))
            row.add_prefix(host_avatar(h.initials(), h.color))
            row.set_activatable(True)
            row.kind = ("host", h)
            self.list.append(row)
        if q and not hosts:
            row = Adw.ActionRow(title=GLib.markup_escape_text(f"Kết nối thẳng tới {q}"),
                                subtitle="Địa chỉ mới, chưa có trong danh sách")
            row.add_prefix(Gtk.Image(icon_name="network-server-symbolic"))
            row.set_activatable(True)
            row.kind = ("direct", q)
            self.list.append(row)
        first = self.list.get_row_at_index(0)
        if first:
            self.list.select_row(first)
        self.body.set_visible_child_name("list" if first else "empty")

    def _key(self, _c, keyval, _code, state):
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            row = self.list.get_selected_row()
            idx = row.get_index() if row else -1
            idx += 1 if keyval == Gdk.KEY_Down else -1
            nxt = self.list.get_row_at_index(max(0, idx))
            if nxt:
                self.list.select_row(nxt)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            row = self.list.get_selected_row()
            if row:
                mode = "split" if state & Gdk.ModifierType.CONTROL_MASK else \
                    "files" if state & Gdk.ModifierType.ALT_MASK else "connect"
                self.go(row, mode)
            return True
        return False

    def go(self, row, mode):
        kind, val = getattr(row, "kind", (None, None))
        self.close()
        if kind == "host":
            self.window.connect_host(val, split=mode == "split", files_only=mode == "files")
        elif kind == "direct":
            self.window.connect_direct(val, split=mode == "split", files_only=mode == "files")
