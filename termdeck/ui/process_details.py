"""Cửa sổ Chi tiết tiến trình (PLAN 6.3)."""

from __future__ import annotations

import os
import time
from collections import deque

import psutil
from gi.repository import Adw, Gtk

from termdeck.events import human_duration, human_size
from termdeck.ui.widgets import Graph, label


class ProcessDetails(Adw.Window):
    def __init__(self, window, proc):
        super().__init__(transient_for=window, default_width=620, default_height=640,
                         title=f"{proc.name} — PID {proc.pid}")
        self.window = window
        self.pid = proc.pid
        self.create_time = proc.create_time
        self.cpu_hist: deque = deque(maxlen=120)
        self.mem_hist: deque = deque(maxlen=120)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()
        view.set_content(page)
        self.set_content(view)

        g = Adw.PreferencesGroup(title="Tiến trình")
        page.add(g)
        self.rows = {}
        for key, title in (("cmd", "Dòng lệnh"), ("cwd", "Thư mục làm việc"), ("user", "Người dùng"),
                           ("start", "Bắt đầu"), ("threads", "Số luồng"), ("fds", "File đang mở"),
                           ("ports", "Cổng đang lắng nghe"), ("mem", "Bộ nhớ")):
            r = Adw.ActionRow(title=title)
            r.set_subtitle_selectable(True)
            r.set_subtitle_lines(4)
            g.add(r)
            self.rows[key] = r

        tree_g = Adw.PreferencesGroup(title="Cây tiến trình")
        page.add(tree_g)
        self.tree_label = label("", "mono", "small", selectable=True, wrap=True)
        tree_g.add(self.tree_label)

        graph_g = Adw.PreferencesGroup(title="CPU và RAM từ lúc mở cửa sổ này")
        page.add(graph_g)
        self.graph = Graph(height=80, series=2, colors=["#3584e4", "#9141ac"])
        graph_g.add(self.graph)

        env_g = Adw.PreferencesGroup(title="Biến môi trường")
        page.add(env_g)
        self.env_btn = Gtk.Button(label="Hiện biến môi trường", halign=Gtk.Align.START)
        self.env_btn.connect("clicked", self._show_env)
        env_g.add(self.env_btn)
        self.env_label = label("", "mono", "tiny", selectable=True, wrap=True)
        self.env_label.set_visible(False)
        env_g.add(self.env_label)

        self._unsub = window.app.bus.subscribe("sample", self._on_sample)
        self.connect("close-request", lambda *_: (self._unsub(), False)[1])
        self._fill_static()
        if window.app.sampler.latest:
            self._on_sample(window.app.sampler.latest)

    def _proc(self):
        try:
            p = psutil.Process(self.pid)
            if abs(p.create_time() - self.create_time) > 1:
                return None
            return p
        except psutil.Error:
            return None

    def _fill_static(self):
        p = self._proc()
        if not p:
            self.rows["cmd"].set_subtitle("Tiến trình đã kết thúc.")
            return
        with p.oneshot():
            try:
                self.rows["cmd"].set_subtitle(" ".join(p.cmdline()) or p.name())
            except psutil.Error:
                pass
            for key, fn in (("cwd", p.cwd), ("user", p.username)):
                try:
                    self.rows[key].set_subtitle(fn())
                except psutil.Error:
                    self.rows[key].set_subtitle("không đọc được (cần quyền admin)")
            self.rows["start"].set_subtitle(
                time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(p.create_time())) +
                f"  ({human_duration(time.time() - p.create_time())} trước)")
        lines = []
        chain = []
        cur = p
        try:
            while cur is not None and len(chain) < 12:
                chain.append(cur)
                cur = cur.parent()
        except psutil.Error:
            pass
        for depth, c in enumerate(reversed(chain)):
            try:
                lines.append("  " * depth + f"{c.name()} ({c.pid})")
            except psutil.Error:
                pass
        try:
            for ch in p.children()[:20]:
                lines.append("  " * len(chain) + f"└ {ch.name()} ({ch.pid})")
        except psutil.Error:
            pass
        self.tree_label.set_label("\n".join(lines))

    def _show_env(self, *_):
        p = self._proc()
        try:
            env = p.environ() if p else {}
            text = "\n".join(f"{k}={v}" for k, v in sorted(env.items()))
        except psutil.Error:
            text = "Không đọc được (tiến trình của người dùng khác)."
        self.env_label.set_label(text)
        self.env_label.set_visible(True)
        self.env_btn.set_visible(False)

    def _on_sample(self, snap):
        info = snap.procs.get(self.pid)
        if not info or abs(info.create_time - self.create_time) > 1:
            self.rows["mem"].set_subtitle("Tiến trình đã kết thúc.")
            return
        self.cpu_hist.append(min(100.0, info.cpu))
        self.mem_hist.append(info.mem / snap.mem_total * 100 if snap.mem_total else 0)
        self.graph.set_values(list(self.cpu_hist), list(self.mem_hist))
        kind = "PSS" if info.pss is not None else "RSS"
        self.rows["mem"].set_subtitle(f"{human_size(info.mem)} ({kind}) · RSS {human_size(info.rss)} · "
                                      f"CPU {info.cpu:.1f}%")
        self.rows["threads"].set_subtitle(str(info.threads))
        self.rows["ports"].set_subtitle(" ".join(f":{x}" for x in info.ports) or "không có")
        try:
            self.rows["fds"].set_subtitle(str(len(os.listdir(f"/proc/{self.pid}/fd"))))
        except OSError:
            self.rows["fds"].set_subtitle("không đọc được")
