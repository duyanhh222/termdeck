"""App + terminal colour themes (Cài đặt → Giao diện → Theme).

A theme sets libadwaita's named colours (window, sidebar, header bar, cards,
accent) through a CSS provider, forces light or dark style, and gives the
terminal a matching 16-colour palette. "adwaita" keeps the stock look and
follows the light/dark setting.
"""

from __future__ import annotations

from dataclasses import dataclass

from gi.repository import Adw, Gdk, Gtk


@dataclass(frozen=True)
class Theme:
    id: str
    name: str
    dark: bool | None             # None: follow the light/dark setting
    window: str = ""
    sidebar: str = ""             # also header bar and tab list
    view: str = ""                # lists, terminal background
    card: str = ""
    fg: str = ""
    dim: str = ""                 # borders / separators
    accent: str = ""
    term_fg: str = ""
    term_bg: str = ""
    palette: tuple[str, ...] = ()


THEMES: dict[str, Theme] = {t.id: t for t in [
    Theme("adwaita", "Mặc định (GNOME)", None),
    Theme("midnight", "Midnight (tối, kiểu Warp)", True,
          window="#15171c", sidebar="#0f1115", view="#181b21", card="#1f232a", fg="#e4e6ea",
          dim="#2a2f38", accent="#2bb3a3", term_fg="#e4e6ea", term_bg="#181b21",
          palette=("#1f232a", "#ff6b6b", "#4fd18b", "#f5c25b", "#5aa9ff", "#c792ea", "#4fd1c5",
                   "#c8ccd4", "#5c6370", "#ff8787", "#69e3a1", "#ffd479", "#7cbcff", "#d7a8f5",
                   "#6ee7da", "#ffffff")),
    Theme("nord", "Nord", True,
          window="#2e3440", sidebar="#272c36", view="#2e3440", card="#3b4252", fg="#eceff4",
          dim="#434c5e", accent="#88c0d0", term_fg="#d8dee9", term_bg="#2e3440",
          palette=("#3b4252", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#88c0d0",
                   "#e5e9f0", "#4c566a", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead",
                   "#8fbcbb", "#eceff4")),
    Theme("dracula", "Dracula", True,
          window="#282a36", sidebar="#21222c", view="#282a36", card="#343746", fg="#f8f8f2",
          dim="#44475a", accent="#bd93f9", term_fg="#f8f8f2", term_bg="#282a36",
          palette=("#21222c", "#ff5555", "#50fa7b", "#f1fa8c", "#bd93f9", "#ff79c6", "#8be9fd",
                   "#f8f8f2", "#6272a4", "#ff6e6e", "#69ff94", "#ffffa5", "#d6acff", "#ff92df",
                   "#a4ffff", "#ffffff")),
    Theme("gruvbox", "Gruvbox tối", True,
          window="#282828", sidebar="#1d2021", view="#282828", card="#32302f", fg="#ebdbb2",
          dim="#3c3836", accent="#fe8019", term_fg="#ebdbb2", term_bg="#282828",
          palette=("#282828", "#cc241d", "#98971a", "#d79921", "#458588", "#b16286", "#689d6a",
                   "#a89984", "#928374", "#fb4934", "#b8bb26", "#fabd2f", "#83a598", "#d3869b",
                   "#8ec07c", "#ebdbb2")),
    Theme("solarized-light", "Solarized sáng", False,
          window="#eee8d5", sidebar="#e6dfca", view="#fdf6e3", card="#fdf6e3", fg="#4f5f66",
          dim="#d9d2bd", accent="#268bd2", term_fg="#586e75", term_bg="#fdf6e3",
          palette=("#073642", "#dc322f", "#859900", "#b58900", "#268bd2", "#d33682", "#2aa198",
                   "#eee8d5", "#002b36", "#cb4b16", "#586e75", "#657b83", "#839496", "#6c71c4",
                   "#93a1a1", "#fdf6e3")),
]}

ACCENTS = [("", "Theo theme"), ("#3584e4", "Xanh dương"), ("#2190a4", "Xanh ngọc"),
           ("#3a944a", "Xanh lá"), ("#c88800", "Vàng"), ("#ed5b00", "Cam"), ("#e62d42", "Đỏ"),
           ("#d56199", "Hồng"), ("#9141ac", "Tím"), ("#6f8396", "Xám")]

# GNOME Console-like colours for the stock theme
ADWAITA_DARK = ("#ffffff", "#1e1e1e")
ADWAITA_LIGHT = ("#1e1e1e", "#ffffff")
TANGO = ("#171421", "#c01c28", "#26a269", "#a2734c", "#12488b", "#a347ba", "#2aa1b3", "#d0cfcc",
         "#5e5c64", "#f66151", "#33d17a", "#e9ad0c", "#2a7bde", "#c061cb", "#33c7de", "#ffffff")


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
