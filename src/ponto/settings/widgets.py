"""Reusable GTK4 Liquid Glass widgets and crisp SVG icons matching App.dc.html."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk, Pango  # noqa: E402

from .logos import logo_svg  # noqa: E402

_S = 'fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"'

SVG_SHAPES: dict[str, str] = {
    "key": f'<g {_S} stroke-width="1.5"><circle cx="5.5" cy="10.5" r="3"/>'
    '<path d="M7.6 8.4L13.5 2.5M11.5 4.5l1.8 1.8M9.8 6.2l1.4 1.4"/></g>',
    "sparkle": f'<path {_S} stroke-width="1.6" d="M8 1.5l1.5 4.6 4.6 1.5-4.6 1.5L8 13.7 6.5 9.1 1.9 7.6l4.6-1.5z"/>',
    "dock": f'<g {_S} stroke-width="1.5"><rect x="1.5" y="5" width="13" height="6" rx="3"/>'
    '<path d="M5 8h.01M8 8h.01M11 8h.01"/></g>',
    "reading": f'<path {_S} stroke-width="1.5" d="M2.5 3.5h11M2.5 6.5h11M2.5 9.5h7M2.5 12.5h5"/>',
    "target": f'<g {_S} stroke-width="1.5"><circle cx="8" cy="8" r="5.5"/>'
    '<path d="M8 .8v2.4M8 12.8v2.4M.8 8h2.4M12.8 8h2.4"/></g>'
    '<circle cx="8" cy="8" r="1.8" fill="currentColor"/>',
    "sliders": f'<g {_S} stroke-width="1.5"><path d="M2.5 4h6M11.5 4h2M2.5 8h2M7.5 8h6M2.5 12h7M12.5 12h1"/>'
    '<circle cx="10" cy="4" r="1.5"/><circle cx="6" cy="8" r="1.5"/><circle cx="11" cy="12" r="1.5"/></g>',
    "check": f'<path {_S} stroke-width="2" d="M3 8.5l3.2 3.2L13 4.8"/>',
    "close": f'<path {_S} stroke-width="2" d="M4 4l8 8M12 4l-8 8"/>',
    "plus": f'<path {_S} stroke-width="1.8" d="M8 3v10M3 8h10"/>',
    "dots": '<g fill="currentColor"><circle cx="3.5" cy="8" r="1.3"/>'
    '<circle cx="8" cy="8" r="1.3"/><circle cx="12.5" cy="8" r="1.3"/></g>',
    "bars": f'<path {_S} stroke-width="1.8" d="M3 5h10M3 8h10M3 11h10"/>',
    "grip": '<g fill="currentColor"><circle cx="5.5" cy="3" r="1.4"/><circle cx="10.5" cy="3" r="1.4"/>'
    '<circle cx="5.5" cy="8" r="1.4"/><circle cx="10.5" cy="8" r="1.4"/>'
    '<circle cx="5.5" cy="13" r="1.4"/><circle cx="10.5" cy="13" r="1.4"/></g>',
    "eye-off": f'<g {_S} stroke-width="1.5"><path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8s-2.5 4.5-6.5 4.5S1.5 8 1.5 8z"/>'
    '<circle cx="8" cy="8" r="2"/><path d="M2.5 2.5l11 11"/></g>',
    "chat": f'<path {_S} stroke-width="1.5" d="M3 2.5h10a1.5 1.5 0 0 1 1.5 1.5v6A1.5 1.5 0 0 1 13 11.5H7.5L4 14v-2.5H3A1.5 1.5 0 0 1 1.5 10V4A1.5 1.5 0 0 1 3 2.5z"/>',
    "mic": f'<g {_S} stroke-width="1.5"><rect x="5.75" y="1.5" width="4.5" height="8" rx="2.25"/>'
    '<path d="M3.25 7.5a4.75 4.75 0 0 0 9.5 0M8 12.25v2.25"/></g>',
    "gear": f'<g {_S} stroke-width="1.5"><circle cx="8" cy="8" r="2.2"/><circle cx="8" cy="8" r="4.7"/>'
    '<path d="M8 1.2v2.1M8 12.7v2.1M1.2 8h2.1M12.7 8h2.1M3.2 3.2l1.5 1.5M11.3 11.3l1.5 1.5'
    'M3.2 12.8l1.5-1.5M11.3 4.7l1.5-1.5"/></g>',
}

_ICON_CACHE: dict[tuple[str, str], Gio.BytesIcon] = {}


def svg_gicon(name: str, color: str) -> Gio.BytesIcon:
    key = (name, color)
    icon = _ICON_CACHE.get(key)
    if icon is None:
        shape = SVG_SHAPES[name].replace("currentColor", color)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
            f"{shape}</svg>"
        ).encode("utf-8")
        icon = Gio.BytesIcon.new(GLib.Bytes.new(svg))
        _ICON_CACHE[key] = icon
    return icon


def make_svg_image(name: str, color: str, size: int = 16) -> Gtk.Image:
    img = Gtk.Image.new_from_gicon(svg_gicon(name, color))
    img.set_pixel_size(size)
    return img


def make_logo_image(provider_id: str, color: str, size: int = 18) -> Gtk.Image:
    img = Gtk.Image()
    img.set_pixel_size(size)
    set_logo_image(img, provider_id, color)
    return img


def set_logo_image(img: Gtk.Image, provider_id: str, color: str) -> None:
    img.set_from_gicon(Gio.BytesIcon.new(GLib.Bytes.new(logo_svg(provider_id, color))))


def set_svg_image(img: Gtk.Image, name: str, color: str) -> None:
    img.set_from_gicon(svg_gicon(name, color))


def make_page_header(title: str, subtitle: str, *, badge: tuple[str, str] | None = None) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    h1 = Gtk.Label(label=title, xalign=0.0, wrap=True)
    h1.add_css_class("ponto-page-title")
    p = Gtk.Label(label=subtitle, xalign=0.0, wrap=True)
    p.add_css_class("ponto-page-desc")
    if badge is not None:
        trow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        trow.append(h1)
        trow.append(make_badge(badge[0], badge[1]))
        box.append(trow)
    else:
        box.append(h1)
    box.append(p)
    return box


def make_section(title: str, child: Gtk.Widget, footnote: str = "") -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    hdr = Gtk.Label(label=title.upper(), xalign=0.0)
    hdr.add_css_class("ponto-section-title")
    box.append(hdr)
    box.append(child)
    if footnote:
        fn = Gtk.Label(label=footnote, xalign=0.0, wrap=True)
        fn.add_css_class("ponto-footnote")
        box.append(fn)
    return box


def make_hairline() -> Gtk.Widget:
    line = Gtk.Box()
    line.add_css_class("ponto-hairline")
    line.set_hexpand(True)
    return line


class GroupBox(Gtk.Box):
    """Rounded Liquid Glass card holding rows separated by hairlines."""

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("ponto-group")
        self._count = 0

    def add_row(self, widget: Gtk.Widget, *, hairline: bool = True) -> None:
        if self._count > 0 and hairline:
            self.append(make_hairline())
        self.append(widget)
        self._count += 1

    def clear_rows(self) -> None:
        while (child := self.get_first_child()) is not None:
            self.remove(child)
        self._count = 0


def make_row(
    title: str,
    subtitle: str = "",
    control: Gtk.Widget | Sequence[Gtk.Widget] | None = None,
    *,
    badge: tuple[str, str] | None = None,
    subtitle_mono: bool = False,
    indent: bool = False,
    title_widget: Gtk.Widget | None = None,
) -> Gtk.Box:
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
    row.add_css_class("ponto-row")
    if indent:
        row.add_css_class("indent")
    row.set_valign(Gtk.Align.CENTER)

    text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    text_box.set_hexpand(True)
    text_box.set_valign(Gtk.Align.CENTER)

    if title_widget is not None:
        text_box.append(title_widget)
    elif badge is not None:
        trow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        trow.set_valign(Gtk.Align.CENTER)
        lbl = Gtk.Label(label=title, xalign=0.0)
        lbl.add_css_class("ponto-row-title")
        if indent:
            lbl.add_css_class("indent")
        trow.append(lbl)
        trow.append(make_badge(badge[0], badge[1]))
        text_box.append(trow)
    else:
        lbl = Gtk.Label(label=title, xalign=0.0, wrap=True)
        lbl.add_css_class("ponto-row-title")
        if indent:
            lbl.add_css_class("indent")
        text_box.append(lbl)

    if subtitle:
        sub = Gtk.Label(label=subtitle, xalign=0.0, wrap=True)
        sub.add_css_class("ponto-mono-small" if subtitle_mono else "ponto-row-desc")
        text_box.append(sub)

    row.append(text_box)

    if control is not None:
        controls = [control] if isinstance(control, Gtk.Widget) else list(control)
        for ctrl in controls:
            ctrl.set_valign(Gtk.Align.CENTER)
            row.append(ctrl)
    return row


def make_badge(text: str, variant: str = "muted") -> Gtk.Label:
    lbl = Gtk.Label(label=text)
    lbl.add_css_class("ponto-badge")
    if variant == "accent":
        lbl.add_css_class("accent")
    lbl.set_valign(Gtk.Align.CENTER)
    return lbl


def make_dot(tone: str = "green", *, small: bool = False, halo: bool = False) -> Gtk.Box:
    dot = Gtk.Box()
    dot.add_css_class("ponto-dot-sm" if small else "ponto-dot")
    dot.add_css_class(tone)
    if halo:
        dot.add_css_class("halo")
    dot.set_valign(Gtk.Align.CENTER)
    return dot


def make_switch(
    active: bool,
    on_toggle: Callable[[bool], None] | None = None,
    *,
    sensitive: bool = True,
) -> Gtk.Switch:
    sw = Gtk.Switch()
    sw.add_css_class("ponto-switch")
    sw.set_active(bool(active))
    sw.set_sensitive(sensitive)
    sw.set_valign(Gtk.Align.CENTER)
    if on_toggle is not None:
        sw.connect("notify::active", lambda w, _pspec: on_toggle(w.get_active()))
    return sw


class SegmentedControl(Gtk.Box):
    """Pill segmented radio control matching App.dc.html."""

    def __init__(
        self,
        options: Sequence[tuple[str, str]],
        selected: str,
        on_change: Callable[[str], None] | None = None,
        *,
        mono: bool = False,
        compact: bool = False,
        sensitive: bool = True,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.add_css_class("ponto-seg")
        self.set_valign(Gtk.Align.CENTER)
        self._on_change = on_change
        self._selected = selected
        self._buttons: dict[str, Gtk.Button] = {}
        self._updating = False

        for opt_id, label in options:
            btn = Gtk.Button(label=label)
            btn.add_css_class("ponto-seg-btn")
            if mono:
                btn.add_css_class("mono")
            if compact:
                btn.add_css_class("compact")
            btn.set_sensitive(sensitive)
            btn.connect("clicked", self._clicked, opt_id)
            self.append(btn)
            self._buttons[opt_id] = btn
        self._sync_styles()

    def _clicked(self, _btn: Gtk.Button, opt_id: str) -> None:
        if self._updating or opt_id == self._selected:
            return
        self._selected = opt_id
        self._sync_styles()
        if self._on_change is not None:
            self._on_change(opt_id)

    def _sync_styles(self) -> None:
        for opt_id, btn in self._buttons.items():
            if opt_id == self._selected:
                btn.add_css_class("active")
            else:
                btn.remove_css_class("active")

    @property
    def selected(self) -> str:
        return self._selected

    def set_selected(self, opt_id: str) -> None:
        self._updating = True
        try:
            self._selected = opt_id
            self._sync_styles()
        finally:
            self._updating = False


def make_button(
    label: str,
    on_click: Callable[[], None] | None = None,
    *,
    variant: str = "field",
    small: bool = False,
) -> Gtk.Button:
    btn = Gtk.Button(label=label)
    btn.add_css_class("ponto-btn")
    if variant in ("primary", "outline", "danger"):
        btn.add_css_class(variant)
    if small:
        btn.add_css_class("small")
    btn.set_valign(Gtk.Align.CENTER)
    if on_click is not None:
        btn.connect("clicked", lambda _b: on_click())
    return btn


class ValueDropdown(Gtk.DropDown):
    """DropDown backed by (id, label) pairs, preserving unknown current ids."""

    def __init__(
        self,
        options: Sequence[tuple[str, str]],
        selected: str,
        on_change: Callable[[str], None] | None = None,
        *,
        mono: bool = False,
    ) -> None:
        super().__init__()
        self.add_css_class("ponto-dropdown")
        if mono:
            self.add_css_class("mono")
        self.set_valign(Gtk.Align.CENTER)
        self._on_change = on_change
        self._ids: list[str] = []
        self._updating = False
        self.set_options(options, selected)
        self.connect("notify::selected", self._handle_selected)

    def set_options(self, options: Sequence[tuple[str, str]], selected: str) -> None:
        self._updating = True
        try:
            opts = list(options)
            ids = [o[0] for o in opts]
            if selected not in ids and selected != "":
                opts.insert(0, (selected, selected))
                ids.insert(0, selected)
            self._ids = ids
            model = Gtk.StringList.new([o[1] for o in opts])
            self.set_model(model)
            idx = ids.index(selected) if selected in ids else 0
            self.set_selected(idx)
        finally:
            self._updating = False

    def _handle_selected(self, _w: Gtk.DropDown, _pspec) -> None:
        if self._updating:
            return
        idx = self.get_selected()
        if 0 <= idx < len(self._ids) and self._on_change is not None:
            self._on_change(self._ids[idx])

    @property
    def selected_id(self) -> str:
        idx = self.get_selected()
        return self._ids[idx] if 0 <= idx < len(self._ids) else ""


class SliderRow:
    """Row with a styled Gtk.Scale, tabular-nums value label, and optional debounce."""

    def __init__(
        self,
        title: str,
        subtitle: str,
        lo: float,
        hi: float,
        step: float,
        value: float,
        fmt: Callable[[float], str],
        on_change: Callable[[float], None] | None = None,
        *,
        indent: bool = False,
        debounce_ms: int = 0,
        sensitive: bool = True,
    ) -> None:
        self._fmt = fmt
        self._step = step
        self._on_change = on_change
        self._debounce_ms = debounce_ms
        self._timer_id = 0
        self._updating = False

        adj = Gtk.Adjustment(value=value, lower=lo, upper=hi, step_increment=step, page_increment=step * 2)
        self.scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        self.scale.add_css_class("ponto-scale")
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(False)
        self.scale.set_sensitive(sensitive)

        self.value_label = Gtk.Label(label=fmt(value), xalign=1.0)
        self.value_label.add_css_class("ponto-value-label")

        self.scale.connect("value-changed", self._changed)
        self.widget = make_row(title, subtitle, [self.scale, self.value_label], indent=indent)

    def _snap(self, raw: float) -> float:
        if self._step >= 1:
            return float(round(raw / self._step) * self._step)
        snapped = round(raw / self._step) * self._step
        return round(snapped, 4)

    def _changed(self, _scale: Gtk.Scale) -> None:
        if self._updating:
            return
        val = self._snap(self.scale.get_value())
        self.value_label.set_label(self._fmt(val))
        if self._on_change is None:
            return
        if self._debounce_ms > 0:
            if self._timer_id:
                GLib.source_remove(self._timer_id)
            self._timer_id = GLib.timeout_add(self._debounce_ms, self._fire_debounced, val)
        else:
            self._on_change(val)

    def _fire_debounced(self, val: float) -> bool:
        self._timer_id = 0
        if self._on_change is not None:
            self._on_change(val)
        return GLib.SOURCE_REMOVE

    def set_value(self, value: float) -> None:
        self._updating = True
        try:
            self.scale.set_value(value)
            self.value_label.set_label(self._fmt(value))
        finally:
            self._updating = False


def make_ellipsized_label(text: str, css_class: str = "") -> Gtk.Label:
    lbl = Gtk.Label(label=text, xalign=0.0)
    lbl.set_ellipsize(Pango.EllipsizeMode.END)
    if css_class:
        lbl.add_css_class(css_class)
    return lbl
