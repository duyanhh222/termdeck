"""Phase 0 spike 1: VTE (GTK 4) runs bash with our rcfile; OSC 7 and the ssh wrapper work."""
import os
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Vte", "3.91")
from gi.repository import GLib, Gtk, Vte  # noqa: E402

repo = Path(__file__).resolve().parents[1]
results = {}


def on_activate(app):
    win = Gtk.ApplicationWindow(application=app, default_width=700, default_height=400)
    term = Vte.Terminal()
    win.set_child(term)
    win.present()
    env = [f"{k}={v}" for k, v in os.environ.items()] + [
        f"TERMDECK_CM_DIR={os.environ['XDG_RUNTIME_DIR']}/termdeck"]
    term.spawn_async(Vte.PtyFlags.DEFAULT, str(Path.home()),
                     ["/bin/bash", "--rcfile", str(repo / "data" / "shell-hook.bash"), "-i"],
                     env, GLib.SpawnFlags.DEFAULT, None, None, -1, None,
                     lambda t, pid, err: results.__setitem__("pid", pid))

    def step1():
        term.feed_child(b"cd '/tmp/a b' 2>/dev/null || mkdir -p '/tmp/a b' && cd '/tmp/a b'\n")
        term.feed_child(b"type ssh | head -2; echo WRAP=$TERMDECK_SSH_WRAPPED\n")
        return False

    def step2():
        results["cwd_uri"] = term.get_current_directory_uri()
        text = term.get_text_format(Vte.Format.TEXT)
        results["wrapped"] = "ssh is a function" in text and "WRAP=1" in text
        app.quit()
        return False

    GLib.timeout_add(1200, step1)
    GLib.timeout_add(2500, step2)


app = Gtk.Application(application_id="com.kiaisoft.termdeck.spike")
app.connect("activate", on_activate)
app.run([])
print(results)
ok = results.get("cwd_uri", "").endswith("/tmp/a%20b") and results.get("wrapped")
print("SPIKE OK" if ok else "SPIKE FAIL")
sys.exit(0 if ok else 1)
