"""Shared UI helpers: graphs, tree tables, small widgets."""

from __future__ import annotations

import math
import time

from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Graphene, Gsk, Gtk, Pango  # noqa: E402

from termdeck.events import human_size  # noqa: F401,E402  (re-export)


def level_class(percent: float, warn: float = 70, bad: float = 90) -> str:
    return "bad" if percent >= bad else "warn" if percent >= warn else "ok"


def set_level(bar: Gtk.LevelBar, fraction: float, cls: str | None = None) -> None:
    bar.set_value(max(0.0, min(1.0, fraction)))
    for c in ("ok", "warn", "bad", "gray", "yellow"):
        bar.remove_css_class(c)
    bar.add_css_class(cls or level_class(fraction * 100))


def level_bar(thin: bool = True) -> Gtk.LevelBar:
    bar = Gtk.LevelBar(min_value=0, max_value=1)
    bar.set_mode(Gtk.LevelBarMode.CONTINUOUS)
    for name in ("low", "high", "full"):
        bar.remove_offset_value(name)
    if thin:
        bar.add_css_class("thin")
    bar.set_valign(Gtk.Align.CENTER)
    return bar


def label(text: str = "", *classes: str, xalign: float = 0.0, ellipsize: bool = False,
          wrap: bool = False, selectable: bool = False) -> Gtk.Label:
    lb = Gtk.Label(label=text, xalign=xalign)
    for c in classes:
        lb.add_css_class(c)
    if ellipsize:
        lb.set_ellipsize(Pango.EllipsizeMode.END)
    if wrap:
        lb.set_wrap(True)
        lb.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if selectable:
        lb.set_selectable(True)
    return lb


def badge(text: str, kind: str) -> Gtk.Label:
    lb = Gtk.Label(label=text)
    lb.add_css_class("badge")
    lb.add_css_class(kind)
    lb.set_valign(Gtk.Align.CENTER)
    return lb


def dot(color: str = "") -> Gtk.Box:
    d = Gtk.Box()
    d.add_css_class("dot")
    if color:
        d.add_css_class(color)
    d.set_valign(Gtk.Align.CENTER)
    return d


def icon_button(icon: str, tooltip: str, cb: Callable | None = None, flat=True) -> Gtk.Button:
    b = Gtk.Button(icon_name=icon, tooltip_text=tooltip)
    if flat:
        b.add_css_class("flat")
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def text_button(text: str, cb: Callable | None = None, *classes: str) -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in classes:
        b.add_css_class(c)
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def color_index(hex_color: str) -> int:
    from termdeck.ssh.hosts import COLORS
    try:
        return COLORS.index(hex_color)
    except ValueError:
        return abs(hash(hex_color)) % len(COLORS)


def host_avatar(initials: str, color: str) -> Gtk.Label:
    lb = Gtk.Label(label=initials)
    lb.add_css_class("host-avatar")
    lb.add_css_class(f"c{color_index(color)}")
    lb.set_valign(Gtk.Align.CENTER)
    return lb


def rgba(spec: str) -> Gdk.RGBA:
    c = Gdk.RGBA()
    c.parse(spec)
    return c


def accent(widget: Gtk.Widget) -> Gdk.RGBA:
    sm = Adw.StyleManager.get_default()
    try:
        return sm.get_accent_color_rgba()
    except AttributeError:
        return rgba("#3584e4")


def _with_alpha(c: Gdk.RGBA, a: float) -> Gdk.RGBA:
    out = Gdk.RGBA()
    out.red, out.green, out.blue, out.alpha = c.red, c.green, c.blue, a
    return out


def _series_paths(values: list[float], w: float, h: float):
    """(line path, closed area path) for values 0..100 across w x h."""
    n = len(values)
    pts = [(i / (n - 1) * w, h - 2 - max(0, min(100, v)) / 100 * (h - 4)) for i, v in enumerate(values)]
    line = Gsk.PathBuilder.new()
    area = Gsk.PathBuilder.new()
    line.move_to(*pts[0])
    area.move_to(0, h)
    area.line_to(*pts[0])
    for p in pts[1:]:
        line.line_to(*p)
        area.line_to(*p)
    area.line_to(w, h)
    area.close()
    return line.to_path(), area.to_path()


class Graph(Gtk.Widget):
    """Line graph of the last N values (0..100). Several series allowed.
    Drawn with GSK paths (no pycairo needed)."""

    __gtype_name__ = "TermDeckGraph"

    def __init__(self, height: int = 54, series: int = 1, colors: list[str] | None = None,
                 show_grid: bool = True):
        super().__init__()
        self.set_size_request(-1, height)
        self.set_hexpand(True)
        self.values: list[list[float]] = [[] for _ in range(series)]
        self.colors = colors or ["#3584e4", "#9141ac", "#26a269", "#e66100"]
        self.show_grid = show_grid
        self.hover_x: float | None = None
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._motion)
        motion.connect("leave", self._leave)
        self.add_controller(motion)
        self.tooltip_fmt: Callable[[int, list[float]], str] | None = None
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._tooltip)

    def set_values(self, *series: list[float]) -> None:
        self.values = [list(s) for s in series]
        self.queue_draw()

    def _motion(self, _c, x, _y):
        self.hover_x = x
        self.queue_draw()

    def _leave(self, _c):
        self.hover_x = None
        self.queue_draw()

    def _index_at(self, x: float, w: int) -> int | None:
        n = max((len(s) for s in self.values), default=0)
        if n < 2 or w <= 0:
            return None
        return max(0, min(n - 1, round(x / w * (n - 1))))

    def _tooltip(self, _w, x, _y, _kb, tip):
        i = self._index_at(x, self.get_width())
        if i is None:
            return False
        n = max(len(s) for s in self.values)
        vals = [s[i] for s in self.values if len(s) == n]
        secs = (n - 1 - i) * 2
        text = (self.tooltip_fmt(secs, vals) if self.tooltip_fmt else
                f"{secs} giây trước: " + ", ".join(f"{v:.0f}%" for v in vals))
        tip.set_text(text)
        return True

    def do_snapshot(self, snapshot):
        w, h = self.get_width(), self.get_height()
        if w <= 0 or h <= 0:
            return
        fg = self.get_color()
        if self.show_grid:
            grid = _with_alpha(fg, 0.08)
            for frac in (0.25, 0.5, 0.75):
                r = Graphene.Rect().init(0, round(h * frac), w, 1)
                snapshot.append_color(grid, r)
        many = len(self.values) > 4
        for idx, series in enumerate(self.values):
            if len(series) < 2:
                continue
            col = rgba(self.colors[idx % len(self.colors)]) if not many else accent(self)
            line, area = _series_paths(series, w, h)
            if not many:
                snapshot.append_fill(area, Gsk.FillRule.WINDING, _with_alpha(col, 0.14 if idx == 0 else 0.06))
            snapshot.append_stroke(line, Gsk.Stroke.new(1.0 if many else 1.6),
                                   _with_alpha(col, 0.55 if many else 1.0))
        if self.hover_x is not None:
            r = Graphene.Rect().init(round(self.hover_x), 0, 1, h)
            snapshot.append_color(_with_alpha(fg, 0.35), r)


class Spark(Gtk.Widget):
    """Tiny sparkline for the status bar."""

    __gtype_name__ = "TermDeckSpark"

    def __init__(self, width=60, height=14):
        super().__init__()
        self.set_size_request(width, height)
        self.set_valign(Gtk.Align.CENTER)
        self.values: list[float] = []

    def set_values(self, values):
        self.values = list(values)
        self.queue_draw()

    def do_snapshot(self, snapshot):
        w, h = self.get_width(), self.get_height()
        if len(self.values) < 2 or w <= 0:
            return
        c = accent(self)
        line, area = _series_paths(self.values, w, h)
        snapshot.append_fill(area, Gsk.FillRule.WINDING, _with_alpha(c, 0.35))
        snapshot.append_stroke(line, Gsk.Stroke.new(1.0), _with_alpha(c, 0.9))


# ------------------------------------------------------------------ tables

class Row(GObject.Object):
    """An item in a tree table. `data` is any Python object; `children` a
    Gio.ListStore of Rows (or None for leaves)."""

    __gtype_name__ = "TermDeckRow"
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, key: Any, data: Any, has_children: bool = False):
        super().__init__()
        self.key = key
        self.data = data
        self.children: Gio.ListStore | None = Gio.ListStore(item_type=Row) if has_children else None

    def update(self, data: Any) -> None:
        self.data = data
        self.emit("changed")


def sync_store(store: Gio.ListStore, items: list[tuple[Any, Any]], has_children=None) -> dict:
    """Update `store` in place to hold `items` [(key, data)], keeping existing
    Row objects (so selection and expansion survive). Returns key -> Row."""
    existing = {}
    for i in range(store.get_n_items()):
        r = store.get_item(i)
        existing[r.key] = r
    wanted = {k for k, _ in items}
    # remove gone rows (from the end so indices stay valid)
    for i in range(store.get_n_items() - 1, -1, -1):
        if store.get_item(i).key not in wanted:
            store.remove(i)
    out = {}
    new_rows = []
    for k, d in items:
        r = existing.get(k)
        if r is None:
            r = Row(k, d, has_children(d) if has_children else False)
            new_rows.append(r)
        else:
            r.update(d)
        out[k] = r
    if new_rows:
        store.splice(store.get_n_items(), 0, new_rows)
    return out


class Column:
    def __init__(self, title: str, render: Callable[[Gtk.Widget, Row], None],
                 make: Callable[[], Gtk.Widget] | None = None, expand: bool = False,
                 width: int | None = None, sort_key: Callable[[Any], Any] | None = None,
                 tree: bool = False, xalign: float = 0.0, visible: bool = True, id: str = ""):
        self.title, self.render, self.make = title, render, make
        self.expand, self.width, self.sort_key = expand, width, sort_key
        self.tree, self.xalign, self.visible = tree, xalign, visible
        self.id = id or title


class TreeTable(Gtk.ScrolledWindow):
    """ColumnView over a (tree) list of Rows with sortable columns."""

    def __init__(self, columns: list[Column], tree: bool = False, multi: bool = False,
                 autoexpand: bool = False, populate: Callable[[Row], None] | None = None):
        super().__init__(vexpand=True, hexpand=True)
        self.populate = populate
        self.store = Gio.ListStore(item_type=Row)
        self.tree = tree
        if tree:
            self.tree_model = Gtk.TreeListModel.new(self.store, False, autoexpand, self._children)
            base = self.tree_model
        else:
            base = self.store
        self.view = Gtk.ColumnView()
        self.view.add_css_class("data-table")
        self.view.set_show_column_separators(False)
        self.view.set_reorderable(False)
        self.sorters: list[Gtk.CustomSorter] = []
        self._bound: dict = {}
        self._cell_rows: dict = {}
        self.columns: dict[str, Gtk.ColumnViewColumn] = {}
        for col in columns:
            self.view.append_column(self._make_column(col))
        sorter = self.view.get_sorter()
        if tree:
            sorter = Gtk.TreeListRowSorter.new(sorter)
        self.sort_model = Gtk.SortListModel.new(base, sorter)
        self.selection = (Gtk.MultiSelection.new(self.sort_model) if multi
                          else Gtk.SingleSelection.new(self.sort_model))
        if not multi:
            self.selection.set_autoselect(False)
            self.selection.set_can_unselect(True)
        self.view.set_model(self.selection)
        self.set_child(self.view)

    def _children(self, row: Row):
        if row.children is None:
            return None
        if self.populate is not None:
            self.populate(row)
        return row.children

    @staticmethod
    def row_of(item) -> Row:
        return item.get_item() if isinstance(item, Gtk.TreeListRow) else item

    def _make_column(self, col: Column) -> Gtk.ColumnViewColumn:
        factory = Gtk.SignalListItemFactory()

        def setup(_f, li):
            w = col.make() if col.make else label(xalign=col.xalign, ellipsize=True)
            if col.tree and self.tree:
                exp = Gtk.TreeExpander()
                exp.set_child(w)
                li.set_child(exp)
            else:
                li.set_child(w)

        def bind(_f, li):
            item = li.get_item()
            row = self.row_of(item)
            w = li.get_child()
            if isinstance(w, Gtk.TreeExpander):
                w.set_list_row(item)
                w = w.get_child()
            col.render(w, row)
            hid = row.connect("changed", lambda r: col.render(w, r))
            self._bound[li] = (row, hid)
            self._cell_rows[li.get_child()] = row

        def unbind(_f, li):
            h = self._bound.pop(li, None)
            if h:
                h[0].disconnect(h[1])
            self._cell_rows.pop(li.get_child(), None)
            w = li.get_child()
            if isinstance(w, Gtk.TreeExpander):
                w.set_list_row(None)

        factory.connect("setup", setup)
        factory.connect("bind", bind)
        factory.connect("unbind", unbind)
        c = Gtk.ColumnViewColumn.new(col.title, factory)
        c.set_expand(col.expand)
        c.set_resizable(True)
        c.set_visible(col.visible)
        if col.width:
            c.set_fixed_width(col.width)
        if col.sort_key:
            key = col.sort_key

            def cmp(a, b, _d=None):
                ra, rb = self.row_of(a), self.row_of(b)
                ka, kb = key(ra.data), key(rb.data)
                return (ka > kb) - (ka < kb)
            s = Gtk.CustomSorter.new(cmp, None)
            self.sorters.append(s)
            c.set_sorter(s)
        self.columns[col.id] = c
        return c

    def sort_by(self, col_id: str, descending: bool = True) -> None:
        self.view.sort_by_column(self.columns[col_id],
                                 Gtk.SortType.DESCENDING if descending else Gtk.SortType.ASCENDING)

    def resort(self) -> None:
        for s in self.sorters:
            s.changed(Gtk.SorterChange.DIFFERENT)

    def selected_rows(self) -> list[Row]:
        out = []
        bits = self.selection.get_selection()
        for i in range(bits.get_size()):
            item = self.sort_model.get_item(bits.get_nth(i))
            if item is not None:
                out.append(self.row_of(item))
        return out

    def selected(self) -> Row | None:
        rows = self.selected_rows()
        return rows[0] if rows else None

    def row_at(self, x: float, y: float) -> Row | None:
        """Row under a point in the view's coordinates (for context menus)."""
        w = self.view.pick(x, y, Gtk.PickFlags.DEFAULT)
        while w is not None and w is not self.view:
            row = self._cell_rows.get(w)
            if row is not None:
                return row
            w = w.get_parent()
        return None

    def select_row(self, row: Row) -> None:
        for i in range(self.sort_model.get_n_items()):
            if self.row_of(self.sort_model.get_item(i)) is row:
                self.selection.select_item(i, True)
                return

    # ------------------------------------------------ rubberband + drag-out
    def enable_drag_select(self, activate: Callable[[Row], None],
                           drag_content: Callable[[], Any] | None = None,
                           drag_done: Callable[[], None] | None = None) -> None:
        """Rubberband selection that coexists with dragging rows out.

        GTK's rubberband claims every pointer drag inside the list, so a
        DragSource would never fire. A capture-phase gesture decides per press:
        a plain press on an already-selected row is ours (drag out, or on
        release collapse the selection / activate on double click); anything
        else is left to GTK (click, Ctrl/Shift click, rubberband).
        """
        self._activate_cb, self._drag_content, self._drag_done = activate, drag_content, drag_done
        self._press_row: Row | None = None
        self._press_started = False
        self._last_press: tuple[Row | None, float] = (None, 0.0)
        self._drag = None
        self.view.set_enable_rubberband(True)
        g = Gtk.GestureDrag(button=1, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        g.connect("drag-begin", self._ds_press)
        g.connect("drag-update", self._ds_move)
        g.connect("drag-end", self._ds_release)
        self.view.add_controller(g)

    def _ds_press(self, g, x, y):
        prev_row, prev_t = self._last_press
        now = time.monotonic()
        row = self.row_at(x, y)
        self._last_press = (row, now)
        self._press_row, self._press_started = None, False
        mods = g.get_current_event_state() & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK)
        if row is None or mods or row not in self.selected_rows():
            g.set_state(Gtk.EventSequenceState.DENIED)
            return
        dbl = (Gtk.Settings.get_default().get_property("gtk-double-click-time") or 400) / 1000
        self._press_double = prev_row is row and now - prev_t <= dbl
        self._press_row = row
        g.set_state(Gtk.EventSequenceState.CLAIMED)
        self.view.grab_focus()

    def _ds_move(self, g, dx, dy):
        if self._press_row is None or self._press_started or not self._drag_content:
            return
        if not self.view.drag_check_threshold(0, 0, int(dx), int(dy)):
            return
        self._press_started = True
        content = self._drag_content()
        if content is None:
            return
        native = self.view.get_native()
        drag = Gdk.Drag.begin(native.get_surface(), g.get_device(), content,
                              Gdk.DragAction.COPY, 0, 0)
        if drag is None:
            self._ds_finish(None)
            return
        n = len(self.selected_rows())
        icon = Gtk.DragIcon.get_for_drag(drag)
        tag = Gtk.Label(label=f"{n} mục")
        tag.add_css_class("drag-count")
        icon.set_child(tag)
        self._drag = drag
        drag.connect("dnd-finished", self._ds_finish)
        drag.connect("cancel", lambda d, _reason: (d.drop_done(False), self._ds_finish(d)))

    def _ds_finish(self, _drag):
        self._drag = None
        if self._drag_done:
            self._drag_done()

    def _ds_release(self, _g, _dx, _dy):
        row, self._press_row = self._press_row, None
        if row is None or self._press_started:
            return
        if self._press_double:
            self._activate_cb(row)
        else:
            self.select_row(row)

    def row_at_position(self, pos: int) -> Row | None:
        item = self.sort_model.get_item(pos)
        return self.row_of(item) if item is not None else None


def clear_children(box: Gtk.Widget) -> None:
    child = box.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        if isinstance(box, Gtk.ListBox):
            box.remove(child)
        else:
            box.remove(child)
        child = nxt


def fmt_cpu(p: float) -> str:
    return f"{p:.0f}%" if p >= 10 or p == 0 else f"{p:.1f}%".replace(".", ",")


def popover_menu(parent: Gtk.Widget, items: list[tuple[str, Callable | None]],
                 x: float | None = None, y: float | None = None) -> Gtk.Popover:
    """A simple popover menu of buttons. Items with cb None are drawn dim (disabled);
    a ("", None) item is a separator."""
    pop = Gtk.Popover()
    pop.set_has_arrow(False)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    for text, cb in items:
        if not text:
            box.append(Gtk.Separator())
            continue
        b = Gtk.Button()
        lb = Gtk.Label(label=text, xalign=0)
        b.set_child(lb)
        b.add_css_class("flat")
        if cb is None:
            b.set_sensitive(False)
        else:
            def clicked(_b, cb=cb):
                pop.popdown()
                GLib.idle_add(lambda: (cb(), False)[1])
            b.connect("clicked", clicked)
        box.append(b)
    pop.set_child(box)
    pop.set_parent(parent)
    if x is not None:
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = int(x), int(y), 1, 1
        pop.set_pointing_to(r)
    pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
    pop.popup()
    return pop


def right_click(widget: Gtk.Widget, cb: Callable[[float, float], None]) -> None:
    g = Gtk.GestureClick(button=3)
    g.connect("pressed", lambda _g, _n, x, y: cb(x, y))
    widget.add_controller(g)


def math_clamp(v, lo, hi):
    return max(lo, min(hi, v)) if not math.isnan(v) else lo
