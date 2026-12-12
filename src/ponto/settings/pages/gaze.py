"""Page 5: Eye tracking (status chips, camera picker, calibration, movement, behavior)."""

from __future__ import annotations

import math
import threading

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Adw, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from ...config import ConfigError
from ...i18n import decimal, from_wire, localize, message_of, t
from ...store import set_config_value
from ..devices import list_cameras, read_calibration_meta
from ..widgets import (
    GroupBox,
    SegmentedControl,
    SliderRow,
    ValueDropdown,
    make_button,
    make_dot,
    make_page_header,
    make_row,
    make_section,
    make_switch,
)

# The diagram is a small 1920 px wide screen, so the margin is drawn to scale.
DIAGRAM_SCREEN_W = 1920
DIAGRAM_DOCK = (54.0, 62.0, 92.0, 20.0)  # where the dock starts: x, y, w, h
DIAGRAM_GAZE = (244.0, 141.0)


def _rounded_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _fmt_sec(val: float, prefix: str = "") -> str:
    if abs(val - round(val)) < 0.05:
        return f"{prefix}{int(round(val))} s"
    return f"{prefix}{decimal(val)} s"


class GazePage(Gtk.Box):
    def __init__(self, app_ctx) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self._ctx = app_ctx
        self._settings = app_ctx.settings
        self._state: dict = {}
        self._connected = False
        self._syncing_toggle = False

        self.append(
            make_page_header(
                t("nav.gaze"),
                t("gaze.intro"),
                badge=(t("badge.beta"), "accent"),
            )
        )

        # ---- Hero card: diagram + master switch + status chips
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        hero.add_css_class("ponto-group")

        diag_wrap = Gtk.Box()
        diag_wrap.add_css_class("ponto-wall-inset")
        diag_wrap.set_margin_top(12)
        diag_wrap.set_margin_bottom(12)
        diag_wrap.set_margin_start(12)
        diag_wrap.set_size_request(300, 176)

        self._diagram = Gtk.DrawingArea()
        self._diagram.set_content_width(300)
        self._diagram.set_content_height(176)
        self._diagram.set_draw_func(self._draw_diagram)
        self._diagram.set_tooltip_text(t("gaze.diagram_caption"))
        diag_wrap.append(self._diagram)
        hero.append(diag_wrap)

        hright = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        hright.set_hexpand(True)
        hright.set_valign(Gtk.Align.CENTER)
        hright.set_margin_end(20)
        hright.set_margin_top(12)
        hright.set_margin_bottom(12)

        htop = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        htop.set_valign(Gtk.Align.CENTER)
        htext = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        htext.set_hexpand(True)
        htitle = Gtk.Label(label=t("gaze.master"), xalign=0.0)
        htitle.add_css_class("ponto-gaze-hero-title")
        hdesc = Gtk.Label(
            label=t("gaze.master_desc"),
            xalign=0.0,
            wrap=True,
        )
        hdesc.add_css_class("ponto-row-desc")
        htext.append(htitle)
        htext.append(hdesc)

        self._master_sw = make_switch(False, self._on_master_toggle)
        htop.append(htext)
        htop.append(self._master_sw)
        hright.append(htop)

        self._chips_box = Gtk.FlowBox()
        self._chips_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._chips_box.set_homogeneous(False)
        self._chips_box.set_halign(Gtk.Align.START)
        self._chips_box.set_row_spacing(6)
        self._chips_box.set_column_spacing(6)
        self._chips_box.set_max_children_per_line(3)
        hright.append(self._chips_box)
        hero.append(hright)
        self.append(hero)

        # ---- Camera
        cam_group = GroupBox()
        self._camera_dd = ValueDropdown(
            [(self._ctx.cfg.camera, self._ctx.cfg.camera)],
            self._ctx.cfg.camera,
            self._on_camera_changed,
        )
        cam_group.add_row(
            make_row(
                t("gaze.camera"),
                t("gaze.camera_desc"),
                self._camera_dd,
            )
        )
        cam_group.add_row(
            make_row(
                t("gaze.share"),
                t("gaze.share_desc"),
                make_button(t("gaze.share_button"), self._show_how_to),
            )
        )
        self.append(make_section(t("gaze.camera"), cam_group))

        # ---- Calibration
        cal_group = GroupBox()
        cal_title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cal_title_box.set_valign(Gtk.Align.CENTER)
        self._cal_dot = make_dot("amber")
        self._cal_title = Gtk.Label(label=t("gaze.not_calibrated"), xalign=0.0)
        self._cal_title.add_css_class("ponto-row-title")
        cal_title_box.append(self._cal_dot)
        cal_title_box.append(self._cal_title)

        self._cal_btn = make_button(t("gaze.recalibrate"), self._on_calibrate_clicked, variant="primary")
        cal_group.add_row(
            make_row(
                "",
                t("gaze.calibration_desc"),
                self._cal_btn,
                title_widget=cal_title_box,
            )
        )

        self._point_time_slider = SliderRow(
            t("gaze.point_time"),
            t("gaze.point_time_desc"),
            1.0,
            4.0,
            0.5,
            self._settings.get_double("gaze-point-time"),
            lambda v: _fmt_sec(v, "~"),
            lambda v: self._set_double("gaze-point-time", v),
        )
        cal_group.add_row(self._point_time_slider.widget)

        self._clear_btn = make_button(t("gaze.clear_button"), self._on_clear_calibration, variant="danger")
        cal_group.add_row(
            make_row(
                t("gaze.clear"),
                "~/.config/ponto/gaze.json",
                self._clear_btn,
                subtitle_mono=True,
            )
        )
        self.append(make_section(t("gaze.calibration"), cal_group))

        # ---- Movement
        move_group = GroupBox()
        self._margin_slider = SliderRow(
            t("gaze.margin"),
            t("gaze.margin_desc"),
            0,
            200,
            10,
            self._settings.get_int("gaze-margin"),
            lambda v: f"{int(v)} px",
            lambda v: (self._set_int("gaze-margin", int(v)), self._diagram.queue_draw()),
        )
        move_group.add_row(self._margin_slider.widget)

        self._dwell_slider = SliderRow(
            t("gaze.dwell"),
            t("gaze.dwell_desc"),
            0.0,
            2.0,
            0.1,
            self._settings.get_double("gaze-dwell"),
            lambda v: _fmt_sec(v),
            lambda v: self._set_double("gaze-dwell", v),
        )
        move_group.add_row(self._dwell_slider.widget)

        self._glide_seg = SegmentedControl(
            [("soft", t("gaze.glide_soft")), ("normal", t("gaze.glide_normal")), ("jump", t("gaze.glide_jump"))],
            self._settings.get_string("gaze-glide"),
            lambda v: self._set_str("gaze-glide", v),
        )
        move_group.add_row(
            make_row(
                t("gaze.glide"),
                t("gaze.glide_desc"),
                self._glide_seg,
            )
        )
        self.append(make_section(t("gaze.movement"), move_group))

        # ---- Behavior
        beh_group = GroupBox()
        for key, name, desc in (
            (
                "gaze-autostart",
                t("gaze.autostart"),
                t("gaze.autostart_desc"),
            ),
            (
                "gaze-stop-on-move",
                t("gaze.stop_on_move"),
                t("gaze.stop_on_move_desc"),
            ),
            (
                "gaze-pause-hidden",
                t("gaze.pause_hidden"),
                t("gaze.pause_hidden_desc"),
            ),
            (
                "gaze-warnings",
                t("gaze.warnings"),
                t("gaze.warnings_desc"),
            ),
        ):
            sw = make_switch(
                self._settings.get_boolean(key),
                lambda on, k=key: self._set_bool(k, on),
            )
            beh_group.add_row(make_row(name, desc, sw))
        self.append(
            make_section(
                t("gaze.behavior"),
                beh_group,
                footnote=t("gaze.privacy_note"),
            )
        )

        self._refresh_status()
        self._refresh_cameras_async()

    def _draw_diagram(self, _area, cr, w: int, h: int) -> None:
        """The gaze left the margin, so the dock glides until the gaze is on its edge."""
        margin = self._settings.get_int("gaze-margin")
        pad = margin * w / DIAGRAM_SCREEN_W
        x, y, dw, dh = DIAGRAM_DOCK
        gx, gy = DIAGRAM_GAZE

        self._draw_camera(cr, w / 2, 12)

        # Margin around the starting spot
        zone = (x - pad, y - pad, dw + 2 * pad, dh + 2 * pad, dh / 2 + pad)
        _rounded_rect(cr, *zone)
        cr.set_source_rgba(1, 1, 1, 0.14)
        cr.fill_preserve()
        cr.set_line_width(1.25)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_dash([3.0, 4.0])
        cr.set_source_rgba(1, 1, 1, 0.9)
        cr.stroke()
        cr.set_dash([])
        self._draw_margin_label(cr, x - pad, y - pad - 6, t("gaze.diagram_margin", px=margin))

        # Same rule as dockDelta() in the extension's gaze.js
        dx = gx - (x + dw + pad)
        dy = gy - (y + dh + pad)
        for progress, alpha in ((0.0, 0.30), (0.5, 0.22), (0.8, 0.38)):
            self._draw_mini_dock(cr, x + dx * progress, y + dy * progress, dw, dh, alpha)
        self._draw_mini_dock(cr, x + dx, y + dy, dw, dh, 1.0)

        self._draw_gaze(cr, gx, gy)

    def _draw_camera(self, cr, cx: float, cy: float) -> None:
        for radius, rgba in (
            (6.0, (1, 1, 1, 0.45)),
            (4.75, (0.07, 0.08, 0.10, 1.0)),
            (2.25, (0.17, 0.25, 0.42, 1.0)),
        ):
            cr.arc(cx, cy, radius, 0, 2 * math.pi)
            cr.set_source_rgba(*rgba)
            cr.fill()
        cr.arc(cx - 1.4, cy - 1.4, 0.9, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 0.85)
        cr.fill()

    def _draw_mini_dock(self, cr, x: float, y: float, w: float, h: float, alpha: float) -> None:
        """A tiny dock: grip, text and round button. Below alpha 1 it is only a trail."""
        dark = self._ctx.theme_name == "dark"
        solid = alpha >= 1.0
        glass = (0.08, 0.09, 0.11) if dark else (0.98, 0.985, 1.0)
        ink = (0.93, 0.95, 0.98) if dark else (0.055, 0.067, 0.086)

        if solid:
            for spread, shade in ((4.0, 0.04), (2.5, 0.06), (1.0, 0.08)):
                _rounded_rect(
                    cr, x - spread, y - spread + 2.5, w + 2 * spread, h + 2 * spread, h / 2 + spread
                )
                cr.set_source_rgba(0.04, 0.09, 0.18, shade)
                cr.fill()

        _rounded_rect(cr, x, y, w, h, h / 2)
        cr.set_source_rgba(*glass, 0.94 * alpha)
        cr.fill_preserve()
        cr.set_line_width(1.0)
        cr.set_source_rgba(1, 1, 1, (0.28 if dark else 1.0) * alpha)
        cr.stroke()
        if not solid:
            return

        cy = y + h / 2
        for col in (0, 1):
            for row in (-1, 0, 1):
                cr.arc(x + 9 + col * 3.5, cy + row * 3.5, 0.9, 0, 2 * math.pi)
                cr.set_source_rgba(*ink, 0.4)
                cr.fill()
        for bx, bw, ink_alpha in ((19, 24, 0.75), (47, 14, 0.35)):
            _rounded_rect(cr, x + bx, cy - 2, bw, 4, 2)
            cr.set_source_rgba(*ink, ink_alpha)
            cr.fill()
        cr.arc(x + w - h / 2, cy, 6, 0, 2 * math.pi)
        cr.set_source_rgba(*ink, 0.14)
        cr.fill()

    def _draw_gaze(self, cr, cx: float, cy: float) -> None:
        glow = cairo.RadialGradient(cx, cy, 4, cx, cy, 22)
        glow.add_color_stop_rgba(0, 62 / 255, 130 / 255, 247 / 255, 0.55)
        glow.add_color_stop_rgba(1, 62 / 255, 130 / 255, 247 / 255, 0.0)
        cr.arc(cx, cy, 22, 0, 2 * math.pi)
        cr.set_source(glow)
        cr.fill()
        cr.arc(cx, cy, 7.5, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 1)
        cr.fill()
        cr.arc(cx, cy, 5.25, 0, 2 * math.pi)
        cr.set_source_rgba(31 / 255, 111 / 255, 235 / 255, 1)
        cr.fill()

    def _draw_margin_label(self, cr, x: float, bottom: float, text: str) -> None:
        layout = self._diagram.create_pango_layout(text)
        font = self._diagram.get_pango_context().get_font_description().copy()
        font.set_absolute_size(10.5 * Pango.SCALE)
        font.set_weight(Pango.Weight.SEMIBOLD)
        layout.set_font_description(font)
        tw, th = layout.get_pixel_size()
        bw, bh = tw + 14, th + 4
        _rounded_rect(cr, x, bottom - bh, bw, bh, bh / 2)
        cr.set_source_rgba(0.05, 0.11, 0.22, 0.62)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, 1)
        cr.move_to(x + 7, bottom - bh + 2)
        PangoCairo.show_layout(cr, layout)

    def _refresh_cameras_async(self) -> None:
        def worker() -> None:
            cams = list_cameras()
            GLib.idle_add(self._apply_cameras, cams)

        threading.Thread(target=worker, name="ponto-cameras", daemon=True).start()

    def _apply_cameras(self, cams: list[tuple[str, str]]) -> bool:
        cur = self._ctx.cfg.camera
        opts = list(cams)
        if cur and all(v != cur for v, _ in opts):
            opts.insert(0, (cur, cur))
        if not opts:
            opts = [("DroidCam", "DroidCam")]
        self._camera_dd.set_options(opts, cur)
        return GLib.SOURCE_REMOVE

    def _refresh_status(self) -> None:
        gaze = self._state.get("gaze", "off")
        detail = from_wire(self._state, "gaze_detail")
        panel_ok = bool(self._connected and self._state.get("panel", False))
        meta = read_calibration_meta(self._ctx.gaze_path)

        # Master switch state
        self._syncing_toggle = True
        try:
            self._master_sw.set_active(gaze not in ("off", None, ""))
            self._master_sw.set_sensitive(panel_ok)
        finally:
            self._syncing_toggle = False
        self._cal_btn.set_sensitive(panel_ok)

        # Status chips
        while (child := self._chips_box.get_first_child()) is not None:
            self._chips_box.remove(child)

        if gaze in ("tracking", "no_face", "calibrating"):
            cam_chip = ("green", t("gaze.chip_camera_on"))
        elif gaze == "no_camera":
            cam_chip = ("red", detail or t("gaze.chip_camera_missing"))
        else:
            cam_chip = ("gray", t("gaze.chip_camera_off"))

        if gaze == "tracking":
            face_chip = ("green", t("gaze.chip_face_on"))
        elif gaze == "no_face":
            face_chip = ("amber", t("gaze.chip_face_missing"))
        elif gaze == "calibrating":
            face_chip = ("amber", t("gaze.chip_calibrating"))
        else:
            face_chip = ("gray", t("gaze.chip_face_off"))

        if meta is not None:
            cal_chip = ("green", t("gaze.calibrated", px=meta.error_px))
        else:
            cal_chip = ("amber", t("gaze.chip_not_calibrated"))

        for tone, text in (cam_chip, face_chip, cal_chip):
            chip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            chip.add_css_class("ponto-chip")
            chip.set_valign(Gtk.Align.CENTER)
            chip.append(make_dot(tone, small=True))
            chip.append(Gtk.Label(label=text))
            self._chips_box.append(chip)

        # Calibration section status
        for tone in ("green", "amber", "red", "gray"):
            self._cal_dot.remove_css_class(tone)
        if meta is not None:
            self._cal_dot.add_css_class("green")
            self._cal_title.set_label(t("gaze.calibrated", px=meta.error_px))
            self._cal_btn.set_label(t("gaze.recalibrate"))
            self._clear_btn.set_sensitive(True)
        else:
            self._cal_dot.add_css_class("amber")
            self._cal_title.set_label(t("gaze.not_calibrated"))
            self._cal_btn.set_label(t("gaze.calibrate"))
            self._clear_btn.set_sensitive(False)

    def on_shown(self) -> None:
        self._refresh_status()
        self._refresh_cameras_async()

    def on_engine_state(self, state: dict, connected: bool) -> None:
        self._state = state
        self._connected = connected
        self._refresh_status()

    def on_calibration_event(self, _msg: dict) -> None:
        self._refresh_status()

    def _on_master_toggle(self, _on: bool) -> None:
        if self._syncing_toggle:
            return
        self._ctx.engine.ui("gaze-toggle")

    def _on_calibrate_clicked(self) -> None:
        self._ctx.engine.ui("calibrate")

    def _on_clear_calibration(self) -> None:
        if not self._ctx.engine.calibrate_clear():
            try:
                self._ctx.gaze_path.unlink(missing_ok=True)
            except OSError:
                pass
        self._refresh_status()
        self._ctx.flash_status(t("gaze.cleared"))

    def _on_camera_changed(self, camera: str) -> None:
        try:
            self._ctx.cfg = set_config_value(self._ctx.config_path, "camera", camera)
            self._ctx.engine.reload()
            self._ctx.flash_status(t("status.applied"))
        except ConfigError as exc:
            self._ctx.flash_status(localize(message_of(exc)))

    def _show_how_to(self) -> None:
        dialog = Adw.AlertDialog(
            heading=t("gaze.share"),
            body=t("gaze.share_body"),
        )
        dialog.add_response("ok", t("gaze.share_ok"))
        dialog.set_default_response("ok")
        dialog.present(self._ctx.window)

    def _set_bool(self, key: str, val: bool) -> None:
        self._settings.set_boolean(key, val)
        self._ctx.flash_status(t("status.applied"))

    def _set_str(self, key: str, val: str) -> None:
        self._settings.set_string(key, val)
        self._ctx.flash_status(t("status.applied"))

    def _set_int(self, key: str, val: int) -> None:
        self._settings.set_int(key, val)
        self._ctx.flash_status(t("status.applied"))

    def _set_double(self, key: str, val: float) -> None:
        self._settings.set_double(key, float(val))
        self._ctx.flash_status(t("status.applied"))

    def on_theme_changed(self) -> None:
        self._diagram.queue_draw()
