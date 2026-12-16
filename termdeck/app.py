"""Adw.Application: shared services, actions, keyboard shortcuts."""

from __future__ import annotations

import os
import sys
from collections import deque

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Vte", "3.91")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from termdeck import paths  # noqa: E402
from termdeck.cleaner.idle import SampleStore  # noqa: E402
from termdeck.config import Config, WindowState  # noqa: E402
from termdeck.events import EventBus  # noqa: E402
from termdeck.monitor.sampler import ProcessSampler  # noqa: E402
from termdeck.ssh.hosts import HostStore  # noqa: E402
from termdeck.ssh.transfers import TransferQueue  # noqa: E402

VERSION = "0.1.0"

ACCELS = {
    "win.new-tab": ["<Ctrl><Shift>t"],
    "win.close-tab": ["<Ctrl><Shift>w"],
    "win.prev-tab": ["<Ctrl>Page_Up"],
    "win.next-tab": ["<Ctrl>Page_Down"],
    "win.split-h": ["<Ctrl><Shift>o"],
    "win.split-v": ["<Ctrl><Shift>e"],
    "win.focus-left": ["<Alt>Left"],
    "win.focus-right": ["<Alt>Right"],
    "win.focus-up": ["<Alt>Up"],
    "win.focus-down": ["<Alt>Down"],
    "win.copy": ["<Ctrl><Shift>c"],
    "win.paste": ["<Ctrl><Shift>v"],
    "win.find": ["<Ctrl><Shift>f"],
    "win.zoom-in": ["<Ctrl>plus", "<Ctrl>equal", "<Ctrl>KP_Add"],
    "win.zoom-out": ["<Ctrl>minus", "<Ctrl>KP_Subtract"],
    "win.zoom-reset": ["<Ctrl>0"],
    "win.toggle-hosts": ["F8"],
    "win.quick-connect": ["<Ctrl><Shift>k"],
    "win.toggle-panel": ["F9"],
    "win.panel-1": ["<Ctrl><Shift>exclam", "<Ctrl><Shift>1"],
    "win.panel-2": ["<Ctrl><Shift>at", "<Ctrl><Shift>2"],
    "win.panel-3": ["<Ctrl><Shift>numbersign", "<Ctrl><Shift>3"],
    "win.panel-4": ["<Ctrl><Shift>dollar", "<Ctrl><Shift>4"],
    "win.upload": ["<Ctrl><Shift>u"],
    "win.fullscreen": ["F11"],
    "app.preferences": ["<Ctrl>comma"],
}
for _i in range(1, 10):
    ACCELS[f"win.tab-{_i}"] = [f"<Alt>{_i}"]


class TermDeckApp(Adw.Application):
    def __init__(self, unique: bool = True):
        flags = Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        if not unique:
            flags |= Gio.ApplicationFlags.NON_UNIQUE
        super().__init__(application_id=paths.APP_ID, flags=flags)
        self.debug: dict = {}
        self.add_main_option("screenshot", 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             "Debug: save a PNG of the window and quit", "PATH")
        self.add_main_option("delay", 0, GLib.OptionFlags.NONE, GLib.OptionArg.INT,
                             "Debug: milliseconds before the screenshot", "MS")
        self.add_main_option("panel", 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             "Open this panel (monitor, disk, cleaner, files)", "NAME")
        self.add_main_option("hosts", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Show the Hosts sidebar", None)
        self.add_main_option("run", 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             "Debug: type this command in the first tab", "CMD")
        self.add_main_option("demo", 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             "Debug: trigger a UI action (scan-disk, scan-cleaner, idle, quick, editor, prefs)", "NAME")
        self.add_main_option("new-window", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Mở cửa sổ mới", None)
        self.add_main_option("working-directory", ord("w"), GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             "Open the first tab here", "DIR")
        self.started = False

    def do_command_line(self, cmdline):
        opts = cmdline.get_options_dict().end().unpack()
        self.debug = opts
        if not self.started:
            self.activate()
        elif opts.get("working-directory") and not opts.get("new-window") and self.get_active_window():
            # "Mở TermDeck tại đây" while running: a new tab in the current window
            win = self.get_active_window()
            win.new_tab(cwd=opts["working-directory"])
            win.present()
        else:
            win = self.new_window()
            if opts.get("working-directory"):
                first = win.active_pane()
                win.new_tab(cwd=opts["working-directory"])
                if first:
                    win.tab_view.close_page(win.page_of(first))
        return 0

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.started = False
        self.bus = EventBus()
        self.bus.dispatch = lambda fn: GLib.idle_add(fn)
        self.config = Config()
        self.window_state = WindowState()
        self.sample_store = SampleStore()
        self.sampler = ProcessSampler(self.bus, interval=float(self.config.get("monitor", "interval")))
        self.sampler_core_history = [deque([0.0] * 60, maxlen=60) for _ in range(self.sampler.ncpu)]
        self.bus.subscribe("sample", self._on_sample)
        self.hosts = HostStore()
        self.transfers = TransferQueue(self.bus, parallel=int(self.config.get("ssh", "parallel")))

        css = Gtk.CssProvider()
        css.load_from_path(str(paths.data_file("style.css")))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        from termdeck.ui.themes import ThemeManager
        self.theme = ThemeManager(self.config)
        self.theme.apply()
        for name, cb in (("new-window", lambda: self.new_window()),
                         ("preferences", self.show_preferences),
                         ("about", self.show_about),
                         ("quit", self.quit)):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, cb=cb: cb())
            self.add_action(a)
        for action, keys in ACCELS.items():
            self.set_accels_for_action(action, keys)
        self.sampler.start()

    def _on_sample(self, snap):
        for i, v in enumerate(snap.per_cpu[:len(self.sampler_core_history)]):
            self.sampler_core_history[i].append(v)
        # Long-sleeping detection needs CPU samples over time, even when the panel is closed.
        self.sample_store.update(snap.procs)
        if int(snap.time) % 300 < 6:
            self.sample_store.save()

    def do_activate(self):
        if self.started:
            win = self.get_active_window()
            if win:
                win.present()
            return
        self.started = True
        from termdeck.window import MainWindow
        win = MainWindow(self)
        self.transfers.resolver = __import__("termdeck.ui.dialogs", fromlist=["x"]).ConflictAsker(win)
        opts = self.debug
        if opts.get("working-directory"):
            first = win.active_pane()
            win.new_tab(cwd=opts["working-directory"])
            if first:
                win.tab_view.close_page(win.page_of(first))
        win.present()
        if opts.get("hosts"):
            win.hosts_btn.set_active(True)
        if opts.get("panel"):
            GLib.timeout_add(300, lambda: (win.show_panel(opts["panel"]), False)[1])
        if opts.get("run"):
            GLib.timeout_add(800, lambda: (win.active_pane().feed(opts["run"] + "\n"), False)[1])
        if opts.get("demo"):
            GLib.timeout_add(900, lambda: (self._demo(win, opts["demo"]), False)[1])
        if opts.get("screenshot"):
            # headless display: no frame clock driving animations, so show final states
            st = Gtk.Settings.get_default()
            st.set_property("gtk-enable-animations", False)
            if st.props.gtk_xft_dpi <= 0:      # Broadway reports -1, which breaks Adw.Clamp sizing
                st.set_property("gtk-xft-dpi", 96 * 1024)
            GLib.timeout_add(opts.get("delay", 2500), lambda: (self._screenshot(win, opts["screenshot"]), False)[1])

    def new_window(self):
        from termdeck.window import MainWindow
        w = MainWindow(self)
        w.present()
        return w

    def show_preferences(self):
        from termdeck.ui.preferences import Preferences
        win = self.get_active_window()
        Preferences(win).present(win)

    def show_about(self):
        about = Adw.AboutDialog(application_name="TermDeck", version=VERSION,
                                developer_name="TermDeck",
                                comments="Terminal cho Ubuntu, tích hợp theo dõi tài nguyên, "
                                         "dọn rác và chuyển file qua SSH.",
                                application_icon="utilities-terminal")
        about.present(self.get_active_window())

    def do_shutdown(self):
        self.sampler.stop()
        self.sample_store.save()
        Adw.Application.do_shutdown(self)

    # ------------------------------------------------------------ debug
    def _demo(self, win, name):
        if name == "scan-disk":
            win.show_panel("disk")
            win.disk.start_scan(os.path.expanduser("~/Documents"))
        elif name == "scan-cleaner":
            win.show_panel("cleaner")
            win.cleaner.junk.scan_or_stop()
        elif name == "idle":
            win.show_panel("cleaner")
            win.cleaner.idle_btn.set_active(True)
        elif name == "quick":
            win.activate_action("win.quick-connect", None)
        elif name == "editor":
            win.edit_host(self.hosts.hosts[0] if self.hosts.hosts else None)
        elif name.startswith("windows:"):
            # windows:N opens N extra windows; the screenshot shows the last one
            for _ in range(int(name.split(":")[1])):
                win = self.new_window()
            self._shot_target = win
        elif name.startswith("split:"):
            # split:hvh -> h = side by side, v = stacked, applied in order
            for i, c in enumerate(name.split(":")[1]):
                GLib.timeout_add(400 * (i + 1), lambda c=c: (win.split(c == "v"), False)[1])
        elif name.startswith("tab2:"):
            # tab2:<command>@<seconds>: open a 2nd tab running <command>, then go back to tab 1
            cmd, _, back = name[5:].rpartition("@")
            GLib.timeout_add(3500, lambda: (win.new_tab(autorun=cmd), False)[1])
            GLib.timeout_add(int(float(back) * 1000),
                             lambda: (win.tab_view.set_selected_page(win.tab_view.get_nth_page(0)), False)[1])
        elif name == "prefs":
            self.show_preferences()
        elif name.startswith("upload:"):
            # upload:<local path> once the Files panel is connected
            def go():
                c = win.files.conn
                if c and c.cwd and c.session and c.cwd != c.session.home:
                    win.files.upload([name[7:]])
                    return False
                return True
            GLib.timeout_add(500, go)

    def _screenshot(self, win, path, tries: int = 20):
        win = getattr(self, "_shot_target", None) or win
        target = win
        dialog = getattr(win, "get_visible_dialog", lambda: None)()
        paintable = Gtk.WidgetPaintable.new(target)
        w, h = target.get_width(), target.get_height()
        snap = Gtk.Snapshot()
        paintable.snapshot(snap, w, h)
        node = snap.to_node()
        if node is not None:
            gi.require_version("Gsk", "4.0")
            from gi.repository import Gsk
            renderer = Gsk.CairoRenderer()
            renderer.realize_for_display(Gdk.Display.get_default())
            tex = renderer.render_texture(node, None)
            renderer.unrealize()
            tex.save_to_png(path)
            print("screenshot", path, w, h, "dialog" if dialog else "", flush=True)
        elif tries > 0:
            # nothing painted yet (busy main loop): try again shortly
            GLib.timeout_add(500, lambda: (self._screenshot(win, path, tries - 1), False)[1])
            return
        else:
            print("screenshot failed: window has no content", flush=True)
        self.quit()


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv
    # Debug screenshots run as their own instance, never handed to a running one.
    app = TermDeckApp(unique=not any(a.startswith("--screenshot") for a in argv))
    return app.run(argv)
