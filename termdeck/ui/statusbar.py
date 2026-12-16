"""Status bar: CPU (number + 60 s sparkline), RAM, disk /, transfers (PLAN 4 #6)."""

from __future__ import annotations

from gi.repository import Gtk

from termdeck.events import human_size
from termdeck.ui.widgets import Spark, label, level_bar, level_class, set_level


class StatusBar(Gtk.Box):
    def __init__(self, on_open_panel):
        super().__init__(spacing=10)
        self.add_css_class("statusbar")
        self.on_open_panel = on_open_panel

        self.cpu_label = label("CPU —", "numeric")
        self.cpu_spark = Spark()
        self.append(self._item([self.cpu_label, self.cpu_spark], "monitor", "CPU: mở panel Monitor"))

        self.ram_label = label("RAM —", "numeric")
        self.ram_bar = level_bar()
        self.append(self._item([self.ram_label, self.ram_bar], "monitor", "RAM: mở panel Monitor"))

        self.disk_label = label("/ —", "numeric")
        self.disk_bar = level_bar()
        self.append(self._item([self.disk_label, self.disk_bar], "disk", "Ổ đĩa /: mở panel Ổ đĩa"))

        spacer = Gtk.Box(hexpand=True)
        self.append(spacer)

        self.xfer_label = label("", "numeric")
        self.xfer_bar = level_bar()
        self.xfer_item = self._item([Gtk.Image(icon_name="network-transmit-receive-symbolic"),
                                     self.xfer_label, self.xfer_bar], "files", "Truyền file: mở panel Files")
        self.xfer_item.set_visible(False)
        self.append(self.xfer_item)

        self.ssh_label = label("", "dim")
        self.append(self.ssh_label)

    def _item(self, widgets, panel, tip):
        box = Gtk.Box(spacing=6, tooltip_text=tip)
        box.add_css_class("item")
        for w in widgets:
            box.append(w)
        g = Gtk.GestureClick()
        g.connect("released", lambda *_: self.on_open_panel(panel))
        box.add_controller(g)
        box.set_cursor_from_name("pointer")
        return box

    def update(self, snap) -> None:
        cls = level_class(snap.cpu)
        self.cpu_label.set_label(f"CPU {snap.cpu:.0f}%")
        for c in ("num-warn", "num-bad"):
            self.cpu_label.remove_css_class(c)
        if cls != "ok":
            self.cpu_label.add_css_class("num-warn" if cls == "warn" else "num-bad")
        self.cpu_spark.set_values(snap.cpu_history)
        f = snap.mem_used / snap.mem_total if snap.mem_total else 0
        self.ram_label.set_label(f"RAM {human_size(snap.mem_used)} / {human_size(snap.mem_total, 0)}")
        set_level(self.ram_bar, f)
        if snap.root_total:
            d = snap.root_used / snap.root_total
            self.disk_label.set_label(f"/ {d * 100:.0f}%  ({human_size(snap.root_total - snap.root_used)} trống)")
            set_level(self.disk_bar, d)

    def update_transfers(self, done: int, total: int, left: int) -> None:
        if left <= 0:
            self.xfer_item.set_visible(False)
            return
        self.xfer_item.set_visible(True)
        frac = done / total if total else 0
        self.xfer_label.set_label(f"{left} file · {frac * 100:.0f}%")
        set_level(self.xfer_bar, frac, "ok")

    def set_ssh(self, text: str) -> None:
        self.ssh_label.set_label(text)
