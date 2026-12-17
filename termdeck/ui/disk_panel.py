"""Panel Ổ đĩa (PLAN 7)."""

from __future__ import annotations

import os

from gi.repository import Gio, GLib, Gtk

from termdeck.events import human_size
from termdeck.monitor.disk import DiskScanner, Node, partitions
from termdeck.ui import dialogs
from termdeck.ui.widgets import (Column, TreeTable, clear_children, label, level_bar,
                                 popover_menu, right_click, set_level, sync_store)

BLOCKED = {"/", "/home", "/etc", "/usr", "/var", "/boot", "/root", "/bin", "/sbin", "/lib",
           "/lib64", "/opt", "/snap", "/srv", "/tmp", "/proc", "/sys", "/dev", "/run"}


def bar_class(f: float) -> str:
    return "bad" if f > 0.5 else "warn" if f > 0.15 else "yellow" if f > 0.07 else "ok"


class DiskPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.window = window
        for m in ("start", "end"):
            getattr(self, f"set_margin_{m}")(10)
        self.set_margin_bottom(8)
        self.scanner: DiskScanner | None = None
        self.result = None
        self.scan_root = os.path.expanduser("~")
        self.view_root: Node | None = None
        self.populated: list = []

        # 1. partitions
        self.parts_box = Gtk.Box(spacing=8)
        sc = Gtk.ScrolledWindow(child=self.parts_box, vscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_propagate_natural_height(True)
        self.append(sc)

        # 2. view switch
        sw = Gtk.Box(css_classes=["linked"], halign=Gtk.Align.CENTER)
        self.view_btns = {}
        first = None
        for key, title in (("tree", "Thư mục"), ("largest", "File lớn nhất"), ("types", "Theo loại")):
            b = Gtk.ToggleButton(label=title)
            if first:
                b.set_group(first)
            else:
                first = b
                b.set_active(True)
            b.connect("toggled", lambda btn, k=key: btn.get_active() and self.views.set_visible_child_name(k))
            sw.append(b)
            self.view_btns[key] = b
        self.append(sw)

        # 3. path + rescan
        pbar = Gtk.Box(spacing=6)
        self.crumbs = Gtk.Box(spacing=0, hexpand=True)
        self.path_entry = Gtk.Entry(hexpand=True)
        self.path_entry.connect("activate", self._on_path_entry)
        self.path_stack = Gtk.Stack(hexpand=True)
        crumb_sc = Gtk.ScrolledWindow(child=self.crumbs, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                      hexpand=True)
        crumb_sc.set_propagate_natural_height(True)
        self.path_stack.add_named(crumb_sc, "crumbs")
        self.path_stack.add_named(self.path_entry, "entry")
        pbar.append(self.path_stack)
        edit = Gtk.Button(icon_name="document-edit-symbolic", tooltip_text="Gõ đường dẫn")
        edit.add_css_class("flat")
        edit.connect("clicked", lambda *_: self._edit_path())
        pbar.append(edit)
        self.scan_btn = Gtk.Button(label="Quét")
        self.scan_btn.add_css_class("suggested-action")
        self.scan_btn.connect("clicked", lambda *_: self._scan_or_stop())
        pbar.append(self.scan_btn)
        self.append(pbar)
        self.progress = label("", "dim", "small")
        self.append(self.progress)

        # 4. views
        self.views = Gtk.Stack(vexpand=True)
        self.tree = TreeTable([
            Column("Tên", self._r_name, self._mk_name, expand=True, tree=True,
                   sort_key=lambda n: n.name.lower()),
            Column("", self._r_bar, level_bar, width=80, sort_key=lambda n: n.size),
            Column("Dung lượng", self._r_size, width=90, xalign=1, sort_key=lambda n: n.size,
                   id="size"),
            Column("%", self._r_pct, width=50, xalign=1, sort_key=lambda n: n.size),
        ], tree=True, multi=True, populate=self._populate)
        self.tree.view.set_enable_rubberband(True)
        self.tree.sort_by("size", True)
        self.tree.view.connect("activate", self._on_activate)
        self.tree.selection.connect("selection-changed", lambda *_: self._update_actions())
        right_click(self.tree.view, self._context)
        self.views.add_named(Gtk.Frame(child=self.tree), "tree")

        self.largest = TreeTable([
            Column("File", lambda lb, r: (lb.set_label(r.data[1]), lb.set_tooltip_text(r.data[1])),
                   expand=True, sort_key=lambda d: d[1]),
            Column("Dung lượng", lambda lb, r: lb.set_label(human_size(r.data[0])), width=90,
                   xalign=1, sort_key=lambda d: d[0], id="size"),
        ], multi=True)
        self.largest.view.set_enable_rubberband(True)
        self.largest.sort_by("size", True)
        self.largest.selection.connect("selection-changed", lambda *_: self._update_actions())
        self.views.add_named(Gtk.Frame(child=self.largest), "largest")

        self.types_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.types_box.add_css_class("boxed-list")
        self.views.add_named(Gtk.ScrolledWindow(child=self.types_box), "types")
        self.views.connect("notify::visible-child-name", lambda *_: self._update_actions())

        self.empty = Adw_status("drive-harddisk-symbolic", "Chưa quét",
                                "Bấm Quét để xem thư mục nào đang chiếm chỗ.")
        self.outer = Gtk.Stack(vexpand=True)
        self.outer.add_named(self.empty, "empty")
        self.outer.add_named(self.views, "views")
        self.append(self.outer)

        # 5. actions
        act = Gtk.Box(spacing=6)
        self.unreadable_label = label("", "dim-label", "caption", ellipsize=True)
        self.unreadable_label.set_hexpand(True)
        act.append(self.unreadable_label)
        self.btn_term = Gtk.Button(icon_name="utilities-terminal-symbolic", tooltip_text="Mở terminal tại đây")
        self.btn_term.connect("clicked", lambda *_: self._open_terminal())
        self.btn_files = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Mở trong Files")
        self.btn_files.connect("clicked", lambda *_: self._open_files())
        self.btn_trash = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Chuyển vào thùng rác")
        self.btn_trash.add_css_class("destructive-action")
        self.btn_trash.connect("clicked", lambda *_: self._trash())
        for b in (self.btn_term, self.btn_files, self.btn_trash):
            b.update_property([Gtk.AccessibleProperty.LABEL], [b.get_tooltip_text()])
            act.append(b)
        self.append(act)

        self.refresh_partitions()
        self._set_crumbs(self.scan_root)
        self._update_actions()

    # --------------------------------------------------------- partitions
    def refresh_partitions(self):
        clear_children(self.parts_box)
        for p in partitions():
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            card.add_css_class("card")
            card.add_css_class("card-pad")
            top = Gtk.Box(spacing=6)
            top.append(label(p.mountpoint, "heading"))
            top.append(label(f"{p.percent:.0f}%", "numeric", "dim"))
            card.append(top)
            card.append(label(f"{os.path.basename(p.device)} · {p.fstype}", "dim", "tiny"))
            card.append(label(f"{human_size(p.used)} / {human_size(p.total)}", "small", "numeric"))
            bar = level_bar()
            set_level(bar, p.percent / 100)
            card.append(bar)
            card.set_size_request(150, -1)
            g = Gtk.GestureClick()
            g.connect("released", lambda *_a, mp=p.mountpoint: self.start_scan(mp))
            card.add_controller(g)
            card.set_cursor_from_name("pointer")
            card.set_tooltip_text(f"Quét {p.mountpoint}")
            self.parts_box.append(card)

    # --------------------------------------------------------------- path
    def _set_crumbs(self, path: str):
        clear_children(self.crumbs)
        parts = [p for p in path.split("/") if p]
        acc = ""
        b = Gtk.Button(icon_name="drive-harddisk-symbolic", tooltip_text="/", css_classes=["flat", "crumb"])
        b.connect("clicked", lambda *_: self.go_to("/"))
        self.crumbs.append(b)
        for i, part in enumerate(parts):
            acc += "/" + part
            self.crumbs.append(Gtk.Image(icon_name="go-next-symbolic", css_classes=["dim-label"],
                                         pixel_size=12))
            b = Gtk.Button(label=part, css_classes=["flat", "crumb"])
            if i == len(parts) - 1:
                b.add_css_class("current")        # where we are: bold, like Nautilus' path bar
            b.connect("clicked", lambda *_a, p=acc: self.go_to(p))
            self.crumbs.append(b)
        self.path_entry.set_text(path)
        self.path_stack.set_visible_child_name("crumbs")

    def _edit_path(self):
        self.path_stack.set_visible_child_name("entry")
        self.path_entry.grab_focus()

    def _on_path_entry(self, entry):
        path = os.path.expanduser(entry.get_text().strip())
        if os.path.isdir(path):
            self.go_to(path)
        else:
            self.window.toast("Không có thư mục này.")

    def go_to(self, path: str):
        """Show `path`: inside the current result if possible, else scan it."""
        path = os.path.abspath(path)
        if self.result and self.result.root:
            node = self.result.root.find(path)
            if node and node.is_dir:
                self._show_node(node)
                return
        self.start_scan(path)

    # --------------------------------------------------------------- scan
    def _scan_or_stop(self):
        if self.scanner and not self.result_done:
            self.scanner.cancel()
        else:
            self.start_scan(self.scan_root)

    result_done = True

    def start_scan(self, path: str):
        if self.scanner:
            self.scanner.cancel()
        self.scan_root = path
        self.result = None
        self.result_done = False
        self.populated = []
        self.view_root = None
        self.tree.store.remove_all()
        self.scanner = DiskScanner(path, on_progress=lambda r: GLib.idle_add(self._on_progress, r),
                                   on_done=lambda r: GLib.idle_add(self._on_done, r))
        self.scan_btn.set_label("Dừng")
        self.scan_btn.remove_css_class("suggested-action")
        self._set_crumbs(path)
        self.outer.set_visible_child_name("views")
        self.progress.set_label("Đang quét…")
        self.scanner.start()

    def _on_progress(self, r):
        if r.root is not self.scanner.root:
            return False
        self.result = r
        self.progress.set_label(f"Đang quét… {r.entries:,} mục · {human_size(r.root.size)}".replace(",", "."))
        if self.view_root is None:
            self.view_root = r.root
        self._sync_view()
        return False

    def _on_done(self, r):
        if self.scanner is None or r.root is not self.scanner.root:
            return False
        self.result = r
        self.result_done = True
        self.scan_btn.set_label("Quét lại")
        self.scan_btn.add_css_class("suggested-action")
        state = "Xong" if r.done else "Đã dừng"
        self.progress.set_label(f"{state}: {r.entries:,} mục · {human_size(r.root.size)} · {r.seconds:.1f} giây".replace(",", "."))
        self.view_root = r.root
        self._sync_view()
        self._fill_largest()
        self._fill_types()
        n = len(r.unreadable)
        self.unreadable_label.set_label(f"🔒 {n} thư mục không đọc được" if n else "")
        self.unreadable_label.set_tooltip_text("\n".join(r.unreadable[:30]))
        self.refresh_partitions()
        return False

    def _show_node(self, node: Node):
        self.view_root = node
        self.populated = []
        self.tree.store.remove_all()
        self._set_crumbs(node.path)
        self._sync_view()

    def _sync_view(self):
        root = self.view_root
        if root is None:
            return
        kids = root.entries()
        sync_store(self.tree.store, [(c.path, c) for c in kids],
                   has_children=lambda n: n.is_dir)
        for row in list(self.populated):
            if row.children is not None:
                sync_store(row.children, [(c.path, c) for c in row.data.entries()],
                           has_children=lambda n: n.is_dir)
        self.tree.resort()
        self._update_actions()

    def _populate(self, row):
        if row.children.get_n_items() == 0 and row.data.is_dir:
            sync_store(row.children, [(c.path, c) for c in row.data.entries()],
                       has_children=lambda n: n.is_dir)
            self.populated.append(row)

    def _fill_largest(self):
        sync_store(self.largest.store, [(p, (s, p)) for s, p in self.result.largest])
        self.largest.resort()

    def _fill_types(self):
        clear_children(self.types_box)
        total = sum(v[0] for v in self.result.by_type.values()) or 1
        for t, (size, count) in sorted(self.result.by_type.items(), key=lambda kv: -kv[1][0]):
            row = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6, margin_start=10, margin_end=10)
            row.append(label(t))
            row.get_first_child().set_hexpand(True)
            row.append(label(f"{count:,} file".replace(",", "."), "dim", "small"))
            bar = level_bar()
            bar.set_size_request(90, -1)
            set_level(bar, size / total, bar_class(size / total))
            row.append(bar)
            row.append(label(human_size(size), "numeric"))
            self.types_box.append(row)

    # ------------------------------------------------------------- render
    @staticmethod
    def _mk_name():
        box = Gtk.Box(spacing=6)
        box.append(Gtk.Image(pixel_size=16))
        box.append(label(ellipsize=True))
        return box

    def _r_name(self, box, row):
        n: Node = row.data
        img = box.get_first_child()
        lb = img.get_next_sibling()
        lb.set_label(n.name)
        if n.is_other:
            img.set_from_icon_name("view-more-horizontal-symbolic")
            box.set_tooltip_text("Các file nhỏ còn lại trong thư mục này, gộp thành một dòng")
        elif n.unreadable:
            img.set_from_icon_name("changes-prevent-symbolic")
            box.set_tooltip_text("Không có quyền đọc")
        else:
            img.set_from_icon_name("folder-symbolic" if n.is_dir else "text-x-generic-symbolic")
            box.set_tooltip_text(n.path)

    def _frac(self, n: Node) -> float:
        base = self.view_root.size if self.view_root and self.view_root.size else 1
        return n.size / base

    def _r_bar(self, bar, row):
        f = self._frac(row.data)
        set_level(bar, f, bar_class(f))

    def _r_size(self, lb, row):
        lb.set_label(human_size(row.data.size))

    def _r_pct(self, lb, row):
        lb.set_label(f"{self._frac(row.data) * 100:.0f}%")

    # ------------------------------------------------------------ actions
    def _selected_paths(self) -> list[tuple[str, Node | None]]:
        page = self.views.get_visible_child_name()
        if page == "tree":
            return [(r.data.path, r.data) for r in self.tree.selected_rows() if not r.data.is_other]
        if page == "largest":
            root = self.result.root if self.result else None
            return [(r.data[1], root.find(r.data[1]) if root else None)
                    for r in self.largest.selected_rows()]
        return []

    def _selected_path(self) -> tuple[str, Node | None] | None:
        """The selection when exactly one item is selected (for single-item actions)."""
        sel = self._selected_paths()
        return sel[0] if len(sel) == 1 else None

    def _update_actions(self):
        n = len(self._selected_paths())
        self.btn_files.set_sensitive(n == 1)
        self.btn_term.set_sensitive(n == 1)
        self.btn_trash.set_sensitive(n > 0)
        self.btn_trash.set_tooltip_text(f"Chuyển {n} mục vào thùng rác" if n > 1
                                        else "Chuyển vào thùng rác")

    def _on_activate(self, _v, pos):
        row = self.tree.row_at_position(pos)
        if row and row.data.is_dir:
            self._show_node(row.data)

    def _context(self, x, y):
        row = self.tree.row_at(x, y)
        if not row or row.data.is_other:
            return
        if row not in self.tree.selected_rows():
            self.tree.select_row(row)
        sel = self._selected_paths()
        one = len(sel) == 1
        popover_menu(self.tree.view, [
            ("Mở terminal tại đây", self._open_terminal if one else None),
            ("Mở trong Files", self._open_files if one else None),
            ("Sao chép đường dẫn", lambda: self.get_clipboard().set("\n".join(p for p, _n in sel))),
            ("", None),
            (f"Chuyển {len(sel)} mục vào thùng rác" if not one else "Vào thùng rác", self._trash),
        ], x, y)

    def _open_terminal(self):
        sel = self._selected_path()
        if sel:
            path = sel[0] if os.path.isdir(sel[0]) else os.path.dirname(sel[0])
            self.window.new_tab(cwd=path)

    def _open_files(self):
        sel = self._selected_path()
        if not sel:
            return
        f = Gio.File.new_for_path(sel[0])
        launcher = Gtk.FileLauncher.new(f)
        if os.path.isdir(sel[0]):
            launcher.launch(self.window, None, None, None)
        else:
            launcher.open_containing_folder(self.window, None, None, None)

    def _trash(self):
        sel = self._selected_paths()
        if not sel:
            return
        # a selected folder already covers the selected items inside it
        paths = {p for p, _n in sel}
        sel = [(p, n) for p, n in sel
               if not any(p != q and p.startswith(q.rstrip("/") + "/") for q in paths)]
        home = os.path.realpath(os.path.expanduser("~"))
        items, refused = [], 0
        for path, node in sel:
            try:
                st = os.lstat(path)
            except OSError:
                refused += 1
                continue
            real = os.path.realpath(path)
            if real in BLOCKED or real == home or st.st_uid != os.getuid():
                refused += 1
                continue
            items.append((path, node, node.size if node else st.st_blocks * 512))
        if not items:
            self.window.toast("Mục này không còn tồn tại." if len(sel) == 1 and not os.path.lexists(sel[0][0])
                              else "Không được xoá mục này từ app (thư mục hệ thống hoặc không thuộc quyền của bạn).")
            return
        total = sum(size for _p, _n, size in items)

        def do_trash():
            done, no_trash, failed = [], [], []
            for it in items:
                try:
                    Gio.File.new_for_path(it[0]).trash(None)
                    done.append(it)
                except GLib.Error as e:
                    if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_SUPPORTED):
                        no_trash.append(it)
                    else:
                        failed.append((it, e.message))
            if done:
                self._removed(done, "Đã chuyển vào thùng rác")
            if failed:
                self.window.toast(f"Không chuyển vào thùng rác được: {failed[0][1]}" if len(failed) == 1
                                  else f"{len(failed)} mục không chuyển vào thùng rác được")
            if no_trash:
                what = self._describe(no_trash)
                dialogs.confirm(self.window, f"Xoá hẳn {what}?",
                                "Phân vùng này không có thùng rác. Sẽ bị xoá hẳn, không khôi phục được.",
                                "Xoá hẳn", lambda: self._delete_forever(no_trash))

        body = f"{human_size(total)} sẽ được chuyển vào thùng rác (khôi phục được)."
        if len(items) > 1:
            names = "\n".join(os.path.basename(p) for p, _n, _s in items[:8])
            more = f"\n… và {len(items) - 8} mục khác" if len(items) > 8 else ""
            body = f"{names}{more}\n\n{body}"
        if refused:
            body += f"\n{refused} mục được bỏ qua vì là thư mục hệ thống hoặc không thuộc quyền của bạn."
        dialogs.confirm(self.window, f"Chuyển {self._describe(items)} vào thùng rác?", body,
                        "Vào thùng rác", do_trash)

    @staticmethod
    def _describe(items) -> str:
        return f"\"{os.path.basename(items[0][0])}\"" if len(items) == 1 else f"{len(items)} mục"

    def _delete_forever(self, items):
        import shutil
        done, err = [], None
        for it in items:
            path = it[0]
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
                done.append(it)
            except OSError as e:
                err = e.strerror
        if done:
            self._removed(done, "Đã xoá")
        if err:
            self.window.toast(f"Không xoá được: {err}")

    def _removed(self, items, verb):
        gone = []
        for path, node, _size in items:
            gone.append(path)
            if node is not None and node.parent is not None:
                node.parent.remove_child(node)
        if self.result:
            self.result.largest[:] = [x for x in self.result.largest
                                      if not any(x[1] == g or x[1].startswith(g + "/") for g in gone)]
            self._fill_largest()
        self._sync_view()
        total = sum(size for _p, _n, size in items)
        self.window.toast(f"{verb} {self._describe(items)} ({human_size(total)})")
        self.window.app.sampler.refresh_now()
        self.refresh_partitions()


def Adw_status(icon, title, desc):
    from gi.repository import Adw
    s = Adw.StatusPage(icon_name=icon, title=title, description=desc)
    s.add_css_class("compact")
    return s
