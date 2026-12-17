"""TerminalPane (one VTE + search bar + drop overlay) and TabContent (split tree)."""

from __future__ import annotations

import os
import posixpath
import shlex
import time
import secrets
import urllib.parse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Vte", "3.91")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango, Vte  # noqa: E402

from termdeck.terminal import links, shell_hook  # noqa: E402
from termdeck.terminal.ime import InlineIme  # noqa: E402
from termdeck.terminal.links import PATH_RE  # noqa: E402
from termdeck.terminal.ssh_watcher import SshTarget  # noqa: E402

URL_RE = r"(https?|ftp)://[\w\-.~:/?#\[\]@!$&'()*+,;=%]+[\w/#=&-]"
PCRE2_MULTILINE = 0x00000400

# "auto" follows the app's light/dark style, like GNOME Console
AUTO_DARK = ("#ffffff", "#1e1e1e")
AUTO_LIGHT = ("#1e1e1e", "#ffffff")

PALETTES = {
    "auto": None,
    "gnome": ("#d0cfcc", "#171421", ["#171421", "#c01c28", "#26a269", "#a2734c", "#12488b",
                                      "#a347ba", "#2aa1b3", "#d0cfcc", "#5e5c64", "#f66151",
                                      "#33d17a", "#e9ad0c", "#2a7bde", "#c061cb", "#33c7de",
                                      "#ffffff"]),
    "light": ("#171421", "#ffffff", ["#171421", "#c01c28", "#26a269", "#a2734c", "#12488b",
                                      "#a347ba", "#2aa1b3", "#d0cfcc", "#5e5c64", "#f66151",
                                      "#33d17a", "#e9ad0c", "#2a7bde", "#c061cb", "#33c7de",
                                      "#ffffff"]),
    "solarized-dark": ("#839496", "#002b36", ["#073642", "#dc322f", "#859900", "#b58900",
                                              "#268bd2", "#d33682", "#2aa198", "#eee8d5",
                                              "#002b36", "#cb4b16", "#586e75", "#657b83",
                                              "#839496", "#6c71c4", "#93a1a1", "#fdf6e3"]),
    "tango": ("#d3d7cf", "#2e3436", ["#2e3436", "#cc0000", "#4e9a06", "#c4a000", "#3465a4",
                                     "#75507b", "#06989a", "#d3d7cf", "#555753", "#ef2929",
                                     "#8ae234", "#fce94f", "#729fcf", "#ad7fa8", "#34e2e2",
                                     "#eeeeec"]),
    "monokai": ("#f8f8f2", "#272822", ["#272822", "#f92672", "#a6e22e", "#f4bf75", "#66d9ef",
                                       "#ae81ff", "#a1efe4", "#f8f8f2", "#75715e", "#f92672",
                                       "#a6e22e", "#f4bf75", "#66d9ef", "#ae81ff", "#a1efe4",
                                       "#f9f8f5"]),
}


def _rgba(s):
    c = Gdk.RGBA()
    c.parse(s)
    return c


class TerminalPane(Gtk.Box):
    """One shell. Signals let the window follow title/cwd/exit/focus."""

    __gtype_name__ = "TermDeckPane"
    __gsignals__ = {
        "title-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "exited": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "focused": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "files-dropped": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, app, cwd: str | None = None, autorun: str | None = None,
                 extra_env: dict | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app = app
        self.config = app.config
        # sent to the server with ssh (SetEnv) so the Files panel can find this pane's shell
        self.pane_id = secrets.token_hex(6)
        self.pid = -1
        self.ssh: SshTarget | None = None
        self.hooked = False
        self.host_id: str | None = None       # set when opened from a saved host
        self.cmd_started: float | None = None
        self.unseen_finish = False
        self.custom_title: str | None = None
        self.remote_cwd: str | None = None

        self.term = Vte.Terminal()
        self.term.set_hexpand(True)
        self.term.set_vexpand(True)
        self.term.set_scroll_on_keystroke(True)
        self.term.set_mouse_autohide(True)
        self.term.set_allow_hyperlink(True)
        self.apply_settings()
        self._setup_matches()

        # search bar
        self.search_entry = Gtk.SearchEntry(hexpand=True, placeholder_text="Tìm",
                                            width_chars=4)
        # compact toggles, like GNOME Text Editor
        self.search_regex = Gtk.ToggleButton(label=".*", tooltip_text="Biểu thức chính quy (regex)")
        self.search_case = Gtk.ToggleButton(label="Aa", tooltip_text="Phân biệt hoa thường")
        for b in (self.search_regex, self.search_case):
            b.add_css_class("flat")
        prev_b = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="Kết quả trước (Shift+Enter)")
        next_b = Gtk.Button(icon_name="go-down-symbolic", tooltip_text="Kết quả sau (Enter)")
        prev_b.connect("clicked", lambda *_: self.term.search_find_previous())
        next_b.connect("clicked", lambda *_: self.term.search_find_next())
        sbox = Gtk.Box(spacing=4)
        nav = Gtk.Box(css_classes=["linked"])
        nav.append(prev_b)
        nav.append(next_b)
        for w in (self.search_entry, self.search_regex, self.search_case, nav):
            sbox.append(w)
        self.search_bar = Gtk.SearchBar(child=sbox, show_close_button=True)
        self.search_bar.connect_entry(self.search_entry)
        # A hidden search bar must not count toward the pane's minimum width,
        # otherwise side-by-side splits overflow and get clipped.
        self.search_bar.set_visible(False)
        self.search_bar.connect("notify::search-mode-enabled",
                                lambda b, _p: b.get_search_mode() or b.set_visible(False))
        self.search_entry.connect("search-changed", self._on_search)
        self.search_entry.connect("activate", lambda *_: self.term.search_find_next())
        self.search_regex.connect("toggled", self._on_search)
        self.search_case.connect("toggled", self._on_search)
        self.append(self.search_bar)

        self.overlay = Gtk.Overlay()
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.term)
        scroller.set_kinetic_scrolling(False)
        self.overlay.set_child(scroller)
        self.drop_label = Gtk.Label(label="", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.drop_label.add_css_class("drop-overlay")
        self.drop_label.set_visible(False)
        self.drop_label.set_can_target(False)
        self.overlay.add_overlay(self.drop_label)
        self.append(self.overlay)

        self.term.connect("child-exited", self._on_exit)
        self.term.connect("notify::window-title", lambda *_: self.emit("title-changed"))
        self.term.connect("notify::current-directory-uri", self._on_cwd)
        self.term.connect("selection-changed", self._on_selection)
        self.term.connect("contents-changed", self._on_contents)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self.emit("focused"))
        self.term.add_controller(focus)

        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self._on_click)
        self.term.add_controller(click)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.term.add_controller(keys)
        self.ime = InlineIme(self.term, keys)
        self.ime.set_enabled(bool(self.config.get("terminal", "inline_ime")))

        self._setup_drop()
        self.spawn(cwd, autorun, extra_env)

    # ----------------------------------------------------------- settings
    def apply_settings(self) -> None:
        cfg = self.config
        font = cfg.get("appearance", "font") or self._system_mono()
        size = int(cfg.get("appearance", "font_size") or 12)
        desc = Pango.FontDescription.from_string(font)
        desc.set_size(size * Pango.SCALE)
        self.term.set_font(desc)
        self.term.set_scrollback_lines(int(cfg.get("terminal", "scrollback")))
        if hasattr(self, "ime"):        # first call happens before the key controller exists
            self.ime.set_enabled(bool(cfg.get("terminal", "inline_ime")))
        name = cfg.get("appearance", "palette")
        if name == "auto" or name not in PALETTES:
            from termdeck.ui.themes import terminal_colors
            fg, bg, pal = terminal_colors(cfg)
        else:
            fg, bg, pal = PALETTES[name]
        self.term.set_colors(_rgba(fg), _rgba(bg), [_rgba(c) for c in pal])

    @staticmethod
    def _system_mono() -> str:
        try:
            s = Gio.Settings.new("org.gnome.desktop.interface")
            return s.get_string("monospace-font-name") or "Monospace 12"
        except Exception:
            return "Monospace 12"

    def _setup_matches(self) -> None:
        for rx in (URL_RE, PATH_RE):
            try:
                regex = Vte.Regex.new_for_match(rx, -1, PCRE2_MULTILINE)
                tag = self.term.match_add_regex(regex, 0)
                self.term.match_set_cursor_name(tag, "pointer")
            except GLib.Error:
                pass

    # ---------------------------------------------------------------- spawn
    def spawn(self, cwd: str | None, autorun: str | None, extra_env: dict | None) -> None:
        cfg = self.config
        shell = shell_hook.user_shell(cfg.get("terminal", "shell"))
        env = dict(extra_env or {})
        env["LC_TERMDECK_PANE"] = self.pane_id      # sent by the ssh wrapper (SendEnv)
        if autorun:
            env["TERMDECK_AUTORUN"] = autorun
        argv, envv, self.hooked = shell_hook.build(
            shell, cfg.get("terminal", "shell_hook"), env,
            persist_minutes=cfg.get("ssh", "persist_minutes"))
        if autorun and not self.hooked:
            # No hook (unknown shell): type the command instead.
            GLib.timeout_add(400, lambda: (self.feed(autorun + "\n"), False)[1])
        cwd = cwd if cwd and os.path.isdir(cwd) else os.path.expanduser("~")
        self.term.spawn_async(Vte.PtyFlags.DEFAULT, cwd, argv, envv, GLib.SpawnFlags.DEFAULT,
                              None, None, -1, None, self._spawned)

    def _spawned(self, _term, pid, error, *args):
        if error:
            self.term.feed(f"\r\nKhông khởi động được shell: {error.message}\r\n".encode())
            return
        self.pid = pid

    @property
    def pty_fd(self) -> int:
        pty = self.term.get_pty()
        return pty.get_fd() if pty else -1

    def feed(self, text: str) -> None:
        self.term.feed_child(text.encode())

    # ------------------------------------------------------------ title/cwd
    def cwd(self) -> str | None:
        uri = self.term.get_current_directory_uri()
        if uri:
            p = urllib.parse.urlparse(uri)
            if p.netloc in ("", "localhost", GLib.get_host_name()):
                return urllib.parse.unquote(p.path)
        if self.pid > 0:
            try:
                return os.readlink(f"/proc/{self.pid}/cwd")
            except OSError:
                pass
        return None

    def osc7_remote_dir(self) -> str | None:
        """Remote directory reported by the server's shell (OSC 7), if any."""
        uri = self.term.get_current_directory_uri()
        if not uri:
            return None
        p = urllib.parse.urlparse(uri)
        if p.netloc and p.netloc not in ("localhost", GLib.get_host_name()):
            return urllib.parse.unquote(p.path)
        return None

    def title(self) -> str:
        if self.custom_title:
            return self.custom_title
        if self.ssh:
            return f"ssh {self.ssh.label}"
        wt = self.term.get_window_title()
        if wt and not wt.endswith(("bash", "zsh")) and ":" not in wt:
            return wt
        cwd = self.cwd()
        if cwd:
            home = os.path.expanduser("~")
            if cwd == home:
                return "~"
            return os.path.basename(cwd) or "/"
        return "Terminal"

    def _on_cwd(self, *_):
        self.emit("title-changed")

    def _on_exit(self, _t, status):
        self.emit("exited", status)

    def _on_selection(self, _t):
        if self.config.get("terminal", "copy_on_select") and self.term.get_has_selection():
            self.term.copy_clipboard_format(Vte.Format.TEXT)

    def _on_contents(self, _t):
        pass

    # --------------------------------------------------------- running cmd
    def foreground_process(self) -> tuple[int, str] | None:
        """(pid, name) of a command running in the foreground, None at the prompt."""
        fd = self.pty_fd
        if fd < 0 or self.pid <= 0:
            return None
        try:
            pg = os.tcgetpgrp(fd)
        except OSError:
            return None
        if pg == self.pid:
            return None
        try:
            name = open(f"/proc/{pg}/comm").read().strip()
        except OSError:
            name = "?"
        return pg, name

    def descendants(self) -> set[int]:
        out = {self.pid} if self.pid > 0 else set()
        try:
            import psutil
            out |= {c.pid for c in psutil.Process(self.pid).children(recursive=True)}
        except Exception:
            pass
        return out

    # ------------------------------------------------------------- actions
    def copy(self) -> None:
        self.term.copy_clipboard_format(Vte.Format.TEXT)

    def paste(self) -> None:
        clip = self.get_clipboard()
        clip.read_text_async(None, self._paste_text)

    def _paste_text(self, clip, res):
        try:
            text = clip.read_text_finish(res)
        except GLib.Error:
            return
        if not text:
            return
        if "\n" in text.rstrip("\n") and self.config.get("terminal", "confirm_multiline_paste"):
            from termdeck.ui.dialogs import confirm_paste
            confirm_paste(self.get_root(), text, lambda: self.term.paste_text(text))
        else:
            self.term.paste_text(text)

    def zoom(self, delta: int) -> None:
        if delta == 0:
            self.term.set_font_scale(1.0)
        else:
            self.term.set_font_scale(max(0.4, min(4.0, self.term.get_font_scale() + 0.1 * delta)))

    def show_search(self) -> None:
        self.search_bar.set_visible(True)
        self.search_bar.set_search_mode(True)
        self.search_entry.grab_focus()

    def _on_search(self, *_):
        text = self.search_entry.get_text()
        if not text:
            self.term.search_set_regex(None, 0)
            return
        pattern = text if self.search_regex.get_active() else GLib.Regex.escape_string(text, -1)
        if not self.search_case.get_active():
            pattern = "(?i)" + pattern
        try:
            rx = Vte.Regex.new_for_search(pattern, -1, PCRE2_MULTILINE)
        except GLib.Error:
            return
        self.term.search_set_regex(rx, 0)
        self.term.search_set_wrap_around(True)
        self.term.search_find_previous()

    def _on_click(self, gesture, n, x, y):
        button = gesture.get_current_button()
        state = gesture.get_current_event_state()
        if button == 1 and state & Gdk.ModifierType.CONTROL_MASK:
            uri = self.term.check_hyperlink_at(x, y) if hasattr(self.term, "check_hyperlink_at") else None
            if not uri:
                match, _tag = self.term.check_match_at(x, y)
                uri = match
            if uri:
                self._open_match(uri)
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        elif button == 3:
            self.get_root().show_terminal_menu(self, x, y)
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def _open_match(self, text: str) -> None:
        win = self.get_root()
        remote = bool(self.ssh)
        if text.startswith("file://"):
            host, text = links.from_file_uri(text)
            remote = host not in ("", "localhost", GLib.get_host_name())
        elif "://" in text:
            Gtk.UriLauncher.new(text).launch(win, None, None, None)
            return
        if remote:
            self._reveal_remote(text)
            return
        hit = links.resolve_local(text, self.cwd())
        if not hit:
            win.toast(f"Không tìm thấy “{text}”")
            return
        Gtk.FileLauncher.new(Gio.File.new_for_path(hit[0])).launch(win, None, None, None)

    def _reveal_remote(self, text: str) -> None:
        """Paths printed by a remote shell: show their folder in the Files panel."""
        win = self.get_root()
        files = win.files
        path, _line = links.split_location(text.rstrip(".,;)"))
        conn = files.conn
        if not (self.ssh and self.ssh.ready and conn and conn.session):
            win.toast("Đường dẫn nằm trên máy remote, chưa có kết nối Files")
            return
        if path == "~" or path.startswith("~/"):
            path = posixpath.join(conn.session.home, path[2:])
        elif not path.startswith("/"):
            path = posixpath.join(self.osc7_remote_dir() or conn.cwd or conn.session.home, path)
        path = posixpath.normpath(path)
        folder = path if text.endswith("/") else (posixpath.dirname(path) or "/")
        win.show_panel("files")
        files.navigate(folder)
        win.toast(f"Files: {folder}")

    def _on_key(self, _c, keyval, _code, state):
        return False

    # ------------------------------------------------------------ drag & drop
    def _setup_drop(self) -> None:
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.set_preload(True)
        target.connect("enter", self._drop_enter)
        target.connect("leave", lambda *_: self.drop_label.set_visible(False))
        target.connect("drop", self._drop)
        self.term.add_controller(target)
        text_target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.COPY)
        text_target.connect("drop", lambda _t, v, *_: (self.feed(v), True)[1])
        self.term.add_controller(text_target)

    def _drop_enter(self, target, x, y):
        if self.ssh and self.ssh.ready:
            remote = self.app_window_remote_dir()
            self.drop_label.set_label(f"Thả để tải lên {remote or self.ssh.label}\n"
                                      f"(giữ Shift để chèn đường dẫn)")
            self.drop_label.set_visible(True)
        return Gdk.DragAction.COPY

    def app_window_remote_dir(self) -> str | None:
        win = self.get_root()
        return getattr(win, "files_remote_dir", lambda p: None)(self)

    def _drop(self, target, value, x, y):
        self.drop_label.set_visible(False)
        files = [f.get_path() for f in value.get_files() if f.get_path()]
        if not files:
            return False
        state = Gdk.ModifierType(0)
        dev = target.get_current_drop().get_device() if target.get_current_drop() else None
        if dev is not None:
            state = dev.get_modifier_state()
        if self.ssh and self.ssh.ready and not (state & Gdk.ModifierType.SHIFT_MASK):
            self.emit("files-dropped", files)
        else:
            self.feed(" ".join(shlex.quote(f) for f in files) + " ")
        return True

    def set_ssh(self, target: SshTarget | None) -> None:
        changed = (target is None) != (self.ssh is None) or (
            target and self.ssh and (target.pid != self.ssh.pid or target.ready != self.ssh.ready))
        self.ssh = target
        if changed:
            self.emit("title-changed")

    def track_command(self) -> tuple[str, float] | None:
        """Called every second. Returns (name, seconds) when a long command just finished."""
        fg = self.foreground_process()
        now = time.time()
        if fg and self.cmd_started is None:
            self.cmd_started = now
            self._cmd_name = fg[1]
        elif not fg and self.cmd_started is not None:
            dur = now - self.cmd_started
            self.cmd_started = None
            return getattr(self, "_cmd_name", "?"), dur
        return None


class TabContent(Gtk.Box):
    """Holds one pane or a tree of Gtk.Paned splits."""

    __gtype_name__ = "TermDeckTab"

    def __init__(self, pane: TerminalPane):
        super().__init__()
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.append(pane)
        self.active: TerminalPane = pane
        self.color_class: str | None = None

    def panes(self) -> list[TerminalPane]:
        out = []

        def walk(w):
            if isinstance(w, TerminalPane):
                out.append(w)
            elif isinstance(w, Gtk.Paned):
                walk(w.get_start_child())
                walk(w.get_end_child())
            elif w is not None:
                c = w.get_first_child()
                while c:
                    walk(c)
                    c = c.get_next_sibling()
        walk(self.get_first_child())
        return out

    def split(self, pane: TerminalPane, new: TerminalPane, vertical: bool) -> None:
        parent = pane.get_parent()
        orient = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
        paned = Gtk.Paned(orientation=orient, wide_handle=True)
        paned.set_resize_start_child(True)
        paned.set_resize_end_child(True)
        if isinstance(parent, Gtk.Paned):
            is_start = parent.get_start_child() is pane
            if is_start:
                parent.set_start_child(None)
                paned.set_start_child(pane)
                parent.set_start_child(paned)
            else:
                parent.set_end_child(None)
                paned.set_start_child(pane)
                parent.set_end_child(paned)
        else:
            self.remove(pane)
            paned.set_start_child(pane)
            self.append(paned)
        paned.set_end_child(new)

        def half(*_):
            size = paned.get_width() if not vertical else paned.get_height()
            if size > 0:
                paned.set_position(size // 2)
                return False
            return True
        GLib.idle_add(half)
        self.active = new
        GLib.idle_add(lambda: (new.term.grab_focus(), False)[1])

    def remove_pane(self, pane: TerminalPane) -> bool:
        """Remove a pane; returns True when the tab is now empty."""
        parent = pane.get_parent()
        if not isinstance(parent, Gtk.Paned):
            return True
        other = parent.get_end_child() if parent.get_start_child() is pane else parent.get_start_child()
        parent.set_start_child(None)
        parent.set_end_child(None)
        grand = parent.get_parent()
        if isinstance(grand, Gtk.Paned):
            if grand.get_start_child() is parent:
                grand.set_start_child(other)
            else:
                grand.set_end_child(other)
        else:
            self.remove(parent)
            self.append(other)
        panes = self.panes()
        self.active = panes[0] if panes else None
        if self.active:
            GLib.idle_add(lambda: (self.active.term.grab_focus(), False)[1])
        return False

    def neighbour(self, pane: TerminalPane, direction: str) -> TerminalPane | None:
        """Pane in a direction (left/right/up/down) by geometry."""
        panes = self.panes()
        ok, b = pane.compute_bounds(self)
        if not ok:
            return None
        cx, cy = b.get_x() + b.get_width() / 2, b.get_y() + b.get_height() / 2
        best, best_d = None, 1e9
        for p in panes:
            if p is pane:
                continue
            ok, o = p.compute_bounds(self)
            if not ok:
                continue
            ox, oy = o.get_x() + o.get_width() / 2, o.get_y() + o.get_height() / 2
            dx, dy = ox - cx, oy - cy
            if direction == "left" and dx >= 0 or direction == "right" and dx <= 0:
                continue
            if direction == "up" and dy >= 0 or direction == "down" and dy <= 0:
                continue
            d = abs(dx) + abs(dy)
            if d < best_d:
                best, best_d = p, d
        return best
