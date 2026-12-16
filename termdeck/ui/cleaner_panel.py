"""Panel Dọn dẹp: Dữ liệu rác (PLAN 8) và Tiến trình thừa (PLAN 9)."""

from __future__ import annotations

import os
import signal
import threading
import time

from gi.repository import Adw, Gio, GLib, Gtk

from termdeck.cleaner.engine import CleanerEngine
from termdeck.cleaner.idle import KIND_LABEL, ZOMBIE, IdleDetector, SampleStore
from termdeck.cleaner.rules import (LEVEL_HINT, LEVEL_LABEL, MANUAL, make_rules)
from termdeck.events import human_size
from termdeck.ui import dialogs
from termdeck.ui.widgets import badge, clear_children, label, popover_menu, right_click


class CleanerPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.window = window
        self.config = window.app.config
        for m in ("start", "end"):
            getattr(self, f"set_margin_{m}")(10)
        self.set_margin_bottom(8)

        sw = Gtk.Box(css_classes=["linked"], halign=Gtk.Align.CENTER)
        self.junk_btn = Gtk.ToggleButton(label="Dữ liệu rác", active=True)
        self.idle_btn = Gtk.ToggleButton(label="Tiến trình thừa", group=self.junk_btn)
        sw.append(self.junk_btn)
        sw.append(self.idle_btn)
        self.append(sw)
        self.stack = Gtk.Stack(vexpand=True)
        self.junk = JunkPage(window)
        self.idle = IdlePage(window)
        self.stack.add_named(self.junk, "junk")
        self.stack.add_named(self.idle, "idle")
        self.append(self.stack)
        self.junk_btn.connect("toggled", lambda b: b.get_active() and self.stack.set_visible_child_name("junk"))
        self.idle_btn.connect("toggled", lambda b: b.get_active() and self._show_idle())
        self.junk.on_count = lambda n: self.junk_btn.set_label(f"Dữ liệu rác ({n})" if n else "Dữ liệu rác")
        self.idle.on_count = lambda n: self.idle_btn.set_label(f"Tiến trình thừa ({n})" if n else "Tiến trình thừa")

    def _show_idle(self):
        self.stack.set_visible_child_name("idle")
        self.idle.refresh_if_stale()


# ===================================================================== junk

class JunkPage(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.window = window
        self.config = window.app.config
        self.on_count = lambda n: None
        self.engine: CleanerEngine | None = None
        self.items: dict = {}
        self.checks: dict = {}         # (rule_id, index) -> CheckButton
        self.group_checks: dict = {}
        self.scanning = False
        self.scanned_at = None

        # 2. summary card
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.card.add_css_class("card")
        self.card.add_css_class("card-pad")
        top = Gtk.Box(spacing=8)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        self.total_label = label("", "summary-big")
        self.sub_label = label("", "dim", "small")
        col.append(self.total_label)
        col.append(self.sub_label)
        top.append(col)
        self.scan_btn = Gtk.Button(label="Quét lại", valign=Gtk.Align.CENTER)
        self.scan_btn.connect("clicked", lambda *_: self.scan_or_stop())
        top.append(self.scan_btn)
        menu_btn = Gtk.MenuButton(icon_name="view-more-symbolic", valign=Gtk.Align.CENTER)
        menu_btn.add_css_class("flat")
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        log_b = Gtk.Button(label="Xem nhật ký dọn dẹp")
        log_b.add_css_class("flat")
        log_b.connect("clicked", lambda *_: self._open_log())
        pop_box.append(log_b)
        menu_btn.set_popover(Gtk.Popover(child=pop_box))
        top.append(menu_btn)
        self.card.append(top)
        self.progress = Gtk.ProgressBar(show_text=True)
        self.progress.set_visible(False)
        self.card.append(self.progress)
        self.results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.card.append(self.results_box)

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class("boxed-list")
        sc = Gtk.ScrolledWindow(child=self.list, vexpand=True)
        # loading and empty states instead of an empty boxed list
        spin = Gtk.Spinner(spinning=True, width_request=32, height_request=32)
        busy = Adw.StatusPage(title="Đang tìm dữ liệu rác…",
                              description="Chỉ đọc kích thước, chưa xoá gì.")
        busy.add_css_class("compact")
        busy.set_child(spin)
        clean = Adw.StatusPage(icon_name="emblem-ok-symbolic", title="Không có gì cần dọn",
                               description="Không tìm thấy dữ liệu rác nào đáng kể.")
        clean.add_css_class("compact")
        self.list_stack = Gtk.Stack(vexpand=True)
        self.list_stack.add_named(sc, "list")
        self.list_stack.add_named(busy, "busy")
        self.list_stack.add_named(clean, "clean")
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.append(self.card)
        content.append(self.list_stack)

        foot = Gtk.Box(spacing=6)
        self.sel_label = label("", "dim", "small")
        self.sel_label.set_hexpand(True)
        foot.append(self.sel_label)
        self.preview_btn = Gtk.Button(label="Xem trước")
        self.preview_btn.connect("clicked", lambda *_: self.preview())
        self.clean_btn = Gtk.Button(label="Dọn")
        self.clean_btn.add_css_class("destructive-action")
        self.clean_btn.connect("clicked", lambda *_: self.confirm_clean())
        foot.append(self.preview_btn)
        foot.append(self.clean_btn)
        content.append(foot)

        start = Adw.StatusPage(icon_name="user-trash-symbolic", title="Tìm dữ liệu rác",
                               description="Quét các chỗ hay chứa dữ liệu thừa: thùng rác, cache, "
                                           "gói cũ, log cũ… Chưa xoá gì cho tới khi bạn xem và bấm Dọn.")
        b = Gtk.Button(label="Quét", halign=Gtk.Align.CENTER)
        b.add_css_class("suggested-action")
        b.add_css_class("pill")
        b.connect("clicked", lambda *_: self.scan_or_stop())
        start.set_child(b)
        self.outer = Gtk.Stack(vexpand=True)
        self.outer.add_named(start, "start")
        self.outer.add_named(content, "content")
        self.append(self.outer)

    # ---------------------------------------------------------------- scan
    def scan_or_stop(self):
        if self.scanning:
            if self.engine:
                self.engine.cancel.set()
            return
        self.outer.set_visible_child_name("content")
        self.scanning = True
        clear_children(self.list)
        clear_children(self.results_box)
        self.items = {}
        self.scan_btn.set_label("Dừng")
        self.progress.set_visible(True)
        self.progress.set_fraction(0)
        self.total_label.set_label("Đang quét…")
        self.sub_label.set_label("")
        self.list_stack.set_visible_child_name("busy")
        self.engine = CleanerEngine(make_rules(self.config.data["cleaner"]))

        def progress(rule, i, n):
            GLib.idle_add(lambda: (self.progress.set_fraction(i / max(n, 1)),
                                   self.progress.set_text(rule.name), False)[2])

        def work():
            items = self.engine.scan(progress)
            GLib.idle_add(self._scan_done, items)
        threading.Thread(target=work, daemon=True).start()
        self._update_footer()

    def _scan_done(self, items):
        self.scanning = False
        self.scanned_at = time.time()
        self.items = items
        self.progress.set_visible(False)
        self.scan_btn.set_label("Quét lại")
        self._build_list()
        self.list_stack.set_visible_child_name("list" if any(self.items.values()) else "clean")
        self._update_footer()
        return False

    def _build_list(self):
        clear_children(self.list)
        self.checks, self.group_checks = {}, {}
        n = 0
        for rid in self.engine.order:
            items = self.items.get(rid)
            if not items:
                continue
            rule = self.engine.rules[rid]
            n += 1
            exp = Adw.ExpanderRow(title=rule.name, subtitle=rule.description)
            exp.set_subtitle_lines(2)
            if rule.level != MANUAL:
                gc = Gtk.CheckButton(valign=Gtk.Align.CENTER)
                gc.connect("toggled", lambda b, r=rid: self._group_toggled(r, b))
                exp.add_prefix(gc)
                self.group_checks[rid] = gc
            else:
                # same-size invisible spacer so titles line up with the checkable groups
                sp = Gtk.CheckButton(valign=Gtk.Align.CENTER, opacity=0, can_focus=False, can_target=False)
                sp.update_property([Gtk.AccessibleProperty.LABEL], ["Chọn từng mục bên trong"])
                exp.add_prefix(sp)
            lvl = badge(LEVEL_LABEL[rule.level], rule.level)
            lvl.set_tooltip_text(LEVEL_HINT[rule.level] + ("\n" + rule.consequence if rule.consequence else ""))
            exp.add_suffix(lvl)
            if rule.admin:
                a = badge("admin", "admin")
                a.set_tooltip_text("Sẽ hỏi mật khẩu admin (một lần cho mọi nhóm admin)")
                exp.add_suffix(a)
            exp.add_suffix(label(human_size(sum(i.size for i in items)), "numeric"))
            for idx, it in enumerate(items):
                row = Adw.ActionRow(title=it.label)
                row.set_title_lines(1)
                sub = it.disabled_reason or it.detail or (it.path if it.path and it.path != it.label else "")
                if sub:
                    row.set_subtitle(GLib.markup_escape_text(sub))
                    row.set_subtitle_lines(2)
                cb = Gtk.CheckButton(valign=Gtk.Align.CENTER, active=it.checked and not it.disabled_reason)
                cb.set_sensitive(not it.disabled_reason)
                cb.connect("toggled", lambda b, r=rid, i=idx: self._item_toggled(r, i, b))
                row.add_prefix(cb)
                row.set_activatable_widget(cb)
                row.add_suffix(label(human_size(it.size), "numeric", "dim"))
                self.checks[(rid, idx)] = cb
                if it.path:
                    right_click(row, lambda x, y, p=it.path, w=row: popover_menu(w, [
                        ("Mở trong Files", lambda: self._open_path(p)),
                        ("Sao chép đường dẫn", lambda: self.get_clipboard().set(p))], x, y))
                exp.add_row(row)
            self.list.append(exp)
            self._sync_group(rid)
        self.on_count(n)

    def _group_toggled(self, rid, btn):
        if getattr(self, "_syncing", False):
            return
        active = btn.get_active()
        btn.set_inconsistent(False)
        self._syncing = True
        for idx, it in enumerate(self.items[rid]):
            cb = self.checks[(rid, idx)]
            if cb.get_sensitive():
                cb.set_active(active)
                it.checked = active
        self._syncing = False
        self._update_footer()

    def _item_toggled(self, rid, idx, btn):
        self.items[rid][idx].checked = btn.get_active()
        if not getattr(self, "_syncing", False):
            self._sync_group(rid)
        self._update_footer()

    def _sync_group(self, rid):
        gc = self.group_checks.get(rid)
        if not gc:
            return
        states = [it.checked for it in self.items[rid] if not it.disabled_reason]
        self._syncing = True
        if states and all(states):
            gc.set_inconsistent(False)
            gc.set_active(True)
        elif any(states):
            gc.set_active(False)
            gc.set_inconsistent(True)
        else:
            gc.set_inconsistent(False)
            gc.set_active(False)
        self._syncing = False

    def selected(self):
        return [it for items in self.items.values() for it in items if it.checked and not it.disabled_reason]

    def _update_footer(self):
        sel = self.selected()
        total = sum(i.size for items in self.items.values() for i in items)
        size = sum(i.size for i in sel)
        groups = len({i.rule_id for i in sel})
        self.sel_label.set_label(f"{groups} nhóm · {human_size(size)} đang chọn")
        ok = bool(sel) and not self.scanning
        self.preview_btn.set_sensitive(ok)
        self.clean_btn.set_sensitive(ok)
        if not self.scanning and self.items is not None and self.scanned_at:
            if not getattr(self, "_showing_result", False):
                self.total_label.set_label(f"Dọn được {human_size(total)}")
            self.sub_label.set_label(f"Đang chọn {human_size(size)} · quét lúc "
                                     f"{time.strftime('%H:%M', time.localtime(self.scanned_at))}")

    # ------------------------------------------------------------- preview
    def preview(self):
        sel = self.selected()
        rows = self.engine.preview(sel)
        win = Adw.Window(transient_for=self.window, modal=True, default_width=640, default_height=560,
                         title="Xem trước — những gì sẽ bị xoá")
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        for it, paths, reason in rows:
            rule = self.engine.rules[it.rule_id]
            exp = Adw.ExpanderRow(title=f"{rule.name}: {it.label}",
                                  subtitle=f"{rule.method_label()} · {human_size(it.size)}" +
                                  (f" · BỊ TỪ CHỐI: {reason}" if reason else ""))
            exp.set_title_lines(1)
            for p in paths[:300]:
                r = Adw.ActionRow(title=GLib.markup_escape_text(p))
                r.set_title_lines(1)
                r.add_css_class("monospace")
                exp.add_row(r)
            if len(paths) > 300:
                exp.add_row(Adw.ActionRow(title=f"… và {len(paths) - 300} mục khác"))
            lb.append(exp)
        page = Gtk.ScrolledWindow(child=Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=12,
                                               margin_bottom=12, margin_start=12, margin_end=12))
        page.get_child().append(lb)
        view.set_content(page)
        win.set_content(view)
        win.present()

    # --------------------------------------------------------------- clean
    def confirm_clean(self):
        sel = self.selected()
        by_rule = {}
        for it in sel:
            by_rule.setdefault(it.rule_id, []).append(it)
        groups = []
        for rid, its in by_rule.items():
            rule = self.engine.rules[rid]
            groups.append((rule.name, sum(i.size for i in its), rule.method_label(), rule.admin))
        dialogs.confirm_clean(self.window, groups, lambda: self.clean(sel))

    def clean(self, sel):
        self.scanning = True
        self._update_footer()
        self.progress.set_visible(True)
        self.progress.pulse()
        self.total_label.set_label("Đang dọn…")
        self.scan_btn.set_sensitive(False)

        def prog(rule, item):
            GLib.idle_add(lambda: (self.progress.pulse(), self.progress.set_text(rule.name), False)[2])

        def work():
            res = self.engine.clean(sel, on_progress=prog)
            GLib.idle_add(self._clean_done, res, sel)
        threading.Thread(target=work, daemon=True).start()

    def _clean_done(self, results, sel):
        self.scanning = False
        self.progress.set_visible(False)
        self.scan_btn.set_sensitive(True)
        freed = sum(r.freed for r in results)
        self._showing_result = True
        self.total_label.set_label(f"Đã dọn {human_size(freed)}")
        clear_children(self.results_box)
        for r in results:
            line = Gtk.Box(spacing=6)
            icon = "emblem-ok-symbolic" if r.ok else "dialog-warning-symbolic"
            line.append(Gtk.Image(icon_name=icon))
            text = f"{r.name}: {human_size(r.freed)}" if r.ok else f"{r.name}: {r.errors[0]}"
            lb = label(text, "small", ellipsize=True)
            lb.set_tooltip_text("\n".join(r.errors[:20] + r.skipped[:20]))
            lb.set_hexpand(True)
            line.append(lb)
            if not r.ok:
                retry_items = [i for i in sel if i.rule_id == r.rule_id]
                b = Gtk.Button(label="Thử lại")
                b.add_css_class("flat")
                b.connect("clicked", lambda *_a, its=retry_items: self.clean(its))
                line.append(b)
            self.results_box.append(line)
        # drop cleaned items from the list
        done_rules = {r.rule_id for r in results if r.ok}
        for rid in done_rules:
            self.items[rid] = [i for i in self.items.get(rid, []) if i not in sel]
            if not self.items[rid]:
                del self.items[rid]
        self._build_list()
        self._update_footer()
        self._showing_result = False
        self.total_label.set_label(f"Đã dọn {human_size(freed)}")
        self.window.app.sampler.refresh_now()
        return False

    def _open_path(self, p):
        Gtk.FileLauncher.new(Gio.File.new_for_path(p)).launch(self.window, None, None, None)

    def _open_log(self):
        log = self.engine.log_path if self.engine else None
        from termdeck import paths
        log = log or paths.state_dir() / "cleaner.log"
        if not log.exists():
            self.window.toast("Chưa có nhật ký dọn dẹp.")
            return
        Gtk.FileLauncher.new(Gio.File.new_for_path(str(log))).launch(self.window, None, None, None)


# ===================================================================== idle

class IdlePage(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.window = window
        cfg = window.app.config
        self.on_count = lambda n: None
        self.detector = IdleDetector(cfg.get("cleaner", "idle_hours"), cfg.get("cleaner", "idle_ram_mb"),
                                     ignore=cfg.get("cleaner", "ignore"), store=window.app.sample_store)
        self.suggestions = []
        self.checks = {}
        self.last = 0.0

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        card.add_css_class("card")
        card.add_css_class("card-pad")
        self.title = label("", "summary-big")
        self.sub = label("", "dim", "small")
        card.append(self.title)
        card.append(self.sub)
        self.append(card)

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class("boxed-list")
        self.list.connect("row-activated", self._activated)
        self.append(Gtk.ScrolledWindow(child=self.list, vexpand=True))

        foot = Gtk.Box(spacing=6)
        self.ignore_btn = Gtk.Button(label="Không gợi ý mục này nữa")
        self.ignore_btn.connect("clicked", lambda *_: self._ignore())
        self.ignore_btn.set_hexpand(True)
        self.ignore_btn.set_halign(Gtk.Align.START)
        self.ignore_btn.add_css_class("flat")
        self.kill_btn = Gtk.Button(label="Kết thúc")
        self.kill_btn.add_css_class("destructive-action")
        self.kill_btn.connect("clicked", lambda *_: self._kill())
        foot.append(self.ignore_btn)
        foot.append(self.kill_btn)
        self.append(foot)
        GLib.timeout_add_seconds(60, self._tick)

    def _tick(self):
        if self.get_mapped():
            self.refresh()
        return True

    def refresh_if_stale(self):
        if time.time() - self.last > 55:
            self.refresh()

    def refresh(self):
        snap = self.window.app.sampler.latest
        if snap is None:
            GLib.timeout_add(1000, lambda: (self.refresh(), False)[1])
            return
        self.last = time.time()
        protected = self.window.monitor.protected_pids()
        tabs = {p.pid for p in self.window.all_panes() if p.pid > 0}
        procs = dict(snap.procs)

        def work():
            sugs = self.detector.detect(procs, protected, tabs)
            GLib.idle_add(self._show, sugs)
        threading.Thread(target=work, daemon=True).start()

    def _show(self, sugs):
        self.suggestions = sugs
        clear_children(self.list)
        self.checks = {}
        for s in sugs:
            row = Gtk.ListBoxRow()
            row.sug = s
            box = Gtk.Box(spacing=10, margin_top=8, margin_bottom=8, margin_start=10, margin_end=10)
            cb = Gtk.CheckButton(active=s.checked, valign=Gtk.Align.START)
            cb.connect("toggled", lambda b, s=s: (setattr(s, "checked", b.get_active()), self._footer()))
            self.checks[id(s)] = cb
            box.append(cb)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
            top = Gtk.Box(spacing=8)
            cmd = label(s.proc.display_cmd(), "mono", "small", ellipsize=True)
            cmd.set_hexpand(True)
            cmd.set_tooltip_text(s.proc.display_cmd()[:500])
            top.append(cmd)
            top.append(label(human_size(s.proc.mem), "numeric"))
            col.append(top)
            ports = " · cổng " + ", ".join(f":{p}" for p in s.proc.ports) if s.proc.ports else ""
            col.append(label(f"PID {s.proc.pid} · {s.cwd or '?'}{ports}", "dim", "tiny", ellipsize=True))
            why = Gtk.Box(spacing=6)
            why.append(badge(KIND_LABEL[s.kind], s.kind))
            why.append(label(s.reason + (" Ứng dụng có giao diện: không tick sẵn." if s.gui else ""),
                             "small", wrap=True))
            col.append(why)
            box.append(col)
            row.set_child(box)
            self.list.append(row)
        self.on_count(len(sugs))
        self._footer()
        return False

    def _footer(self):
        sel = [s for s in self.suggestions if s.checked]
        ram = sum(s.proc.mem for s in self.suggestions)
        self.title.set_label(f"{len(self.suggestions)} tiến trình nghi là thừa" if self.suggestions
                             else "Không thấy tiến trình thừa")
        self.sub.set_label(f"Đang giữ {human_size(ram)} RAM · đang chọn {len(sel)} · cập nhật mỗi 60 giây")
        self.kill_btn.set_label(f"Kết thúc {len(sel)} tiến trình")
        self.kill_btn.set_sensitive(bool(sel))
        self.ignore_btn.set_sensitive(bool(sel))

    def _activated(self, _lb, row):
        self.window.show_process_details(row.sug.proc)

    def _ignore(self):
        cfg = self.window.app.config
        ign = list(cfg.get("cleaner", "ignore"))
        for s in self.suggestions:
            if s.checked:
                k = IdleDetector.ignore_key(s.proc, s.cwd)
                if k not in ign:
                    ign.append(k)
        cfg.set("cleaner", "ignore", ign)
        self.detector.ignore = set(ign)
        self.refresh()

    def _kill(self):
        sel = [s for s in self.suggestions if s.checked]
        zombies = [s for s in sel if s.kind == ZOMBIE]
        others = [s for s in sel if s.kind != ZOMBIE]
        for z in zombies:
            try:
                os.kill(z.proc.ppid, signal.SIGCHLD)
            except OSError:
                pass
        names = ", ".join(sorted({s.proc.name for s in others}))[:80]

        def go():
            if others:
                dialogs.terminate(self.window, [s.proc for s in others], f"{len(others)} tiến trình ({names})",
                                  lambda: GLib.timeout_add(600, lambda: (self.refresh(), False)[1]))
            else:
                self.window.toast("Đã nhắc tiến trình cha thu dọn zombie.")
                GLib.timeout_add(800, lambda: (self.refresh(), False)[1])
        if others:
            dialogs.confirm(self.window, f"Kết thúc {len(others)} tiến trình?",
                            "Gửi yêu cầu kết thúc (SIGTERM); sau 5 giây tiến trình nào chưa thoát sẽ hỏi lại.",
                            "Kết thúc", go)
        else:
            go()
