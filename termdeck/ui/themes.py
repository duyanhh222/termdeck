"""App + terminal colour themes (Cài đặt → Giao diện → Theme).

A theme sets libadwaita's named colours (window, sidebar, header bar, cards,
accent) through a CSS provider, forces light or dark style, and gives the
terminal a matching 16-colour palette. "adwaita" keeps the stock look and
follows the light/dark setting.
"""

from __future__ import annotations

from gi.repository import Adw, Gdk, Gtk


from termdeck.themes_data import (ACCENTS, ADWAITA_DARK, ADWAITA_LIGHT, TANGO, THEMES,  # noqa: F401,E402
                                  Theme)


def current(config) -> Theme:
    return THEMES.get(config.get("appearance", "theme"), THEMES["adwaita"])


def _fg_on(hex_color: str) -> str:
    """Readable text colour on top of `hex_color`."""
    c = Gdk.RGBA()
    c.parse(hex_color)
    lum = 0.2126 * c.red + 0.7152 * c.green + 0.0722 * c.blue
    return "#000000" if lum > 0.5 else "#ffffff"


def css_for(theme: Theme, accent: str = "") -> str:
    out = []
    acc = accent or theme.accent
    if theme.window:
        t = theme
        out += [
            f"@define-color window_bg_color {t.window};", f"@define-color window_fg_color {t.fg};",
            f"@define-color view_bg_color {t.view};", f"@define-color view_fg_color {t.fg};",
            f"@define-color headerbar_bg_color {t.sidebar};", f"@define-color headerbar_fg_color {t.fg};",
            f"@define-color headerbar_backdrop_color {t.sidebar};",
            f"@define-color headerbar_border_color {t.dim};",
            f"@define-color headerbar_shade_color {t.dim};",
            f"@define-color sidebar_bg_color {t.sidebar};", f"@define-color sidebar_fg_color {t.fg};",
            f"@define-color sidebar_backdrop_color {t.sidebar};",
            f"@define-color sidebar_shade_color {t.dim};",
            f"@define-color card_bg_color {t.card};", f"@define-color card_fg_color {t.fg};",
            f"@define-color popover_bg_color {t.card};", f"@define-color popover_fg_color {t.fg};",
            f"@define-color dialog_bg_color {t.window};", f"@define-color dialog_fg_color {t.fg};",
            f"@define-color thumbnail_bg_color {t.card};", f"@define-color thumbnail_fg_color {t.fg};",
            f"@define-color borders {t.dim};",
            f"paned > separator {{ background: {t.dim}; }}",
        ]
    if acc:
        out += [f"@define-color accent_bg_color {acc};", f"@define-color accent_color {acc};",
                f"@define-color accent_fg_color {_fg_on(acc)};"]
    return "\n".join(out)


class ThemeManager:
    """Applies the configured theme to the whole display and keeps it in sync."""

    def __init__(self, config):
        self.config = config
        self.provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    def apply(self) -> None:
        theme = current(self.config)
        sm = Adw.StyleManager.get_default()
        if theme.dark is None:
            sm.set_color_scheme({"light": Adw.ColorScheme.FORCE_LIGHT,
                                 "dark": Adw.ColorScheme.FORCE_DARK}
                                .get(self.config.get("appearance", "color_scheme"),
                                     Adw.ColorScheme.DEFAULT))
        else:
            sm.set_color_scheme(Adw.ColorScheme.FORCE_DARK if theme.dark else Adw.ColorScheme.FORCE_LIGHT)
        css = css_for(theme, self.config.get("appearance", "accent") or "")
        if hasattr(self.provider, "load_from_string"):
            self.provider.load_from_string(css)
        else:
            self.provider.load_from_data(css, -1)



def terminal_colors(config) -> tuple[str, str, tuple[str, ...]]:
    """(fg, bg, 16 colours) for the "Theo theme" terminal palette."""
    theme = current(config)
    if theme.term_bg:
        return theme.term_fg, theme.term_bg, theme.palette
    dark = Adw.StyleManager.get_default().get_dark()
    fg, bg = ADWAITA_DARK if dark else ADWAITA_LIGHT
    return fg, bg, TANGO if dark else ("#171421",) + TANGO[1:7] + ("#5e5c64",) + TANGO[8:15] + ("#171421",)
