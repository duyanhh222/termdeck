"""Theme colours shared by the GTK app and the web (Windows) edition. No GTK here."""

from __future__ import annotations

from dataclasses import dataclass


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
