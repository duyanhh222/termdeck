"""Inline input-method typing for the terminal.

Vietnamese engines such as ibus-unikey keep the word being typed in a
"preedit" buffer (the underlined text) and only hand it to the application
when the word ends. In a terminal that means the program inside (a shell, or
a full-screen UI) sees nothing until then, and the underlined text is drawn
wherever the terminal cursor happens to be.

InlineIme sends the preedit to the program as it changes: after each key it
types the difference (backspaces + new characters), so typing behaves like a
plain keyboard. This is the same trick ibus-bamboo calls "backspace mode".
"""

from __future__ import annotations

import os
import unicodedata

BACKSPACE = b"\x7f"


def plan(sent: str, new: str) -> tuple[int, str]:
    """How to turn `sent` (already typed) into `new`: (backspaces, text to type)."""
    sent = unicodedata.normalize("NFC", sent)
    new = unicodedata.normalize("NFC", new)
    i = 0
    for a, b in zip(sent, new):
        if a != b:
            break
        i += 1
    return len(sent) - i, new[i:]


SIMPLE = "gtk-im-context-simple"


class InlineIme:
    """Owns a Gtk.IMContext and mirrors its preedit into the terminal.

    The terminal widget (VTE) has an input context of its own that we cannot
    reach, and two contexts on one widget fight: every key VTE's context passes
    to the input method daemon moves the daemon's focus to it, which resets the
    word being composed in ours. So while a terminal with inline typing has
    keyboard focus, GTK's default input module is switched to the built-in
    "simple" one (VTE follows the default and goes quiet) and only our context,
    pinned to the real module, talks to the daemon. The default is restored
    as soon as focus leaves the terminal, so text fields elsewhere are unaffected.
    """

    _real_id: str | None = None     # the system's input module, e.g. "ibus"; "" = none
    env_module: str | None = None   # GTK_IM_MODULE the app was started with, if any

    def __init__(self, term, key_controller):
        import gi
        gi.require_version("Gtk", "4.0")
        from gi.repository import GLib, Gtk
        self._GLib = GLib
        self._settings = Gtk.Settings.get_default()
        self.term = term
        self.keys = key_controller
        self.sent = ""              # preedit text currently typed into the terminal
        self._clear_id = 0
        self._holding = False       # we switched the default module to SIMPLE
        if InlineIme._real_id is None:
            # GTK_IM_MODULE in the environment beats the setting we need to
            # switch, so move its value into the setting. Shells started in
            # tabs still get the variable (see shell_hook.build).
            env_id = os.environ.pop("GTK_IM_MODULE", None)
            if env_id:
                InlineIme.env_module = env_id
                self._settings.set_property("gtk-im-module", env_id)
            InlineIme._real_id = Gtk.IMMulticontext().get_context_id() or ""
        self.available = InlineIme._real_id not in ("", SIMPLE)
        self.im = Gtk.IMMulticontext()
        if self.available:
            self.im.set_context_id(InlineIme._real_id)
        self.im.set_client_widget(term)
        self.im.set_use_preedit(True)
        self.im.connect("preedit-changed", self._on_preedit)
        self.im.connect("commit", self._on_commit)
        self.enabled = False
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self._claim())
        focus.connect("leave", lambda *_: self._release())
        term.add_controller(focus)

    def set_enabled(self, on: bool) -> None:
        on = on and self.available
        if on == self.enabled:
            return
        if not on:
            self._release()
        self.enabled = on
        self.sent = ""
        self.keys.set_im_context(self.im if on else None)
        if on and self.term.has_focus():
            self._claim()

    def _claim(self) -> None:
        if not self.enabled:
            return
        self._settings.set_property("gtk-im-module", SIMPLE)
        self._holding = True

        def take():
            if self.enabled and self.term.has_focus():
                self.im.focus_in()
            return False
        self._GLib.idle_add(take)

    def _release(self) -> None:
        if not self.enabled:
            return
        self.im.focus_out()
        self.sent = ""
        if self._holding:
            self._holding = False
            if InlineIme.env_module:
                self._settings.set_property("gtk-im-module", InlineIme.env_module)
            else:
                self._settings.reset_property("gtk-im-module")

    def _type(self, target: str) -> None:
        n, text = plan(self.sent, target)
        if n or text:
            self.term.feed_child(BACKSPACE * n + text.encode())
        self.sent = unicodedata.normalize("NFC", target)

    def _cancel_clear(self) -> None:
        if self._clear_id:
            self._GLib.source_remove(self._clear_id)
            self._clear_id = 0

    def _on_preedit(self, im) -> None:
        text = im.get_preedit_string()[0]
        self._cancel_clear()
        if text:
            self._type(text)
        elif self.sent:
            # an empty preedit usually comes right before/after a commit of the
            # same word; wait a moment so we don't erase and retype it
            self._clear_id = self._GLib.timeout_add(40, self._clear)

    def _clear(self) -> bool:
        self._clear_id = 0
        self._type("")
        return False

    def _on_commit(self, _im, text: str) -> None:
        self._cancel_clear()
        self._type(text)
        self.sent = ""              # the word is final; the next preedit starts fresh
