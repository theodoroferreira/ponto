"""Page 5: Seguir o olhar (status chips, camera picker, calibration, movement, behavior)."""

from __future__ import annotations

import math
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from ...config import ConfigError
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

HOW_TO_CAMERA_BODY = """\
Para o Ponto e a chamada (Meet, Zoom, etc.) usarem a mesma câmera ao mesmo tempo:

1. Conecte o DroidCam antes de abrir o navegador.
2. Ative a leitura da câmera pelo PipeWire no navegador:
   • Firefox: abra about:config → media.webrtc.camera.allow-pipewire = true e reinicie o Firefox.
   • Chrome: abra chrome://flags/#enable-webrtc-pipewire-camera → Enabled e reinicie.
3. Feche o OBS se estiver aberto (ele não lê o formato do DroidCam).

Se aparecer "câmera sem formatos", rode fora da chamada:
systemctl --user restart wireplumber"""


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
    return f"{prefix}{val:.1f}".replace(".", ",") + " s"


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
                "Seguir o olhar",
                "A dock acompanha o seu olhar pela tela usando a câmera da chamada. "
                "O texto fica onde você já está olhando, e os olhos não precisam voltar a um ponto fixo longe da câmera.",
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
        htitle = Gtk.Label(label="Seguir o olhar", xalign=0.0)
        htitle.add_css_class("ponto-gaze-hero-title")
        hdesc = Gtk.Label(
            label="⌃❖G ou o alvo na dock. Arrastar a dock ou movê-la pelas setas desliga, "
            "porque você escolheu o lugar.",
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

        # ---- Câmera
        cam_group = GroupBox()
        self._camera_dd = ValueDropdown(
            [(self._ctx.cfg.camera, self._ctx.cfg.camera)],
            self._ctx.cfg.camera,
            self._on_camera_changed,
        )
        cam_group.add_row(
            make_row(
                "Câmera",
                "A mesma da chamada, lida pelo PipeWire",
                self._camera_dd,
            )
        )
        cam_group.add_row(
            make_row(
                "Usar a câmera na chamada ao mesmo tempo",
                "Conecte o DroidCam antes de abrir o navegador e ative a câmera via PipeWire nele",
                make_button("Ver como", self._show_how_to),
            )
        )
        self.append(make_section("Câmera", cam_group))

        # ---- Calibração
        cal_group = GroupBox()
        cal_title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cal_title_box.set_valign(Gtk.Align.CENTER)
        self._cal_dot = make_dot("amber")
        self._cal_title = Gtk.Label(label="Ainda não calibrado", xalign=0.0)
        self._cal_title.add_css_class("ponto-row-title")
        cal_title_box.append(self._cal_dot)
        cal_title_box.append(self._cal_title)

        self._cal_btn = make_button("Calibrar de novo", self._on_calibrate_clicked, variant="primary")
        cal_group.add_row(
            make_row(
                "",
                "Vale para o tamanho deste monitor. Mudou a postura ou o celular de lugar? Refaça.",
                self._cal_btn,
                title_widget=cal_title_box,
            )
        )

        self._point_time_slider = SliderRow(
            "Tempo em cada ponto",
            "9 pontos: centro, cantos e meio das bordas",
            1.0,
            4.0,
            0.5,
            self._settings.get_double("gaze-point-time"),
            lambda v: _fmt_sec(v, "~"),
            lambda v: self._set_double("gaze-point-time", v),
        )
        cal_group.add_row(self._point_time_slider.widget)

        self._clear_btn = make_button("Apagar", self._on_clear_calibration, variant="danger")
        cal_group.add_row(
            make_row(
                "Apagar calibração",
                "~/.config/ponto/gaze.json",
                self._clear_btn,
                subtitle_mono=True,
            )
        )
        self.append(make_section("Calibração", cal_group))

        # ---- Movimento
        move_group = GroupBox()
        self._margin_slider = SliderRow(
            "Margem antes de mexer",
            "Com o olhar dentro da dock e desta margem, ela fica parada",
            0,
            200,
            10,
            self._settings.get_int("gaze-margin"),
            lambda v: f"{int(v)} px",
            lambda v: (self._set_int("gaze-margin", int(v)), self._diagram.queue_draw()),
        )
        move_group.add_row(self._margin_slider.widget)

        self._dwell_slider = SliderRow(
            "Tempo fora antes de mover",
            "Evita que a dock siga uma olhada rápida",
            0.0,
            2.0,
            0.1,
            self._settings.get_double("gaze-dwell"),
            lambda v: _fmt_sec(v),
            lambda v: self._set_double("gaze-dwell", v),
        )
        move_group.add_row(self._dwell_slider.widget)

        self._glide_seg = SegmentedControl(
            [("soft", "Suave"), ("normal", "Normal"), ("jump", "Salto")],
            self._settings.get_string("gaze-glide"),
            lambda v: self._set_str("gaze-glide", v),
        )
        move_group.add_row(
            make_row(
                "Deslocamento",
                "Como a dock anda até o novo ponto",
                self._glide_seg,
            )
        )
        self.append(make_section("Movimento", move_group))

        # ---- Comportamento
        beh_group = GroupBox()
        for key, name, desc in (
            (
                "gaze-autostart",
                "Ligar junto com o motor",
                "Desligado: começa sempre parado e você liga quando quiser",
            ),
            (
                "gaze-stop-on-move",
                "Desligar ao mover a dock à mão",
                "Arrastar pela alça ou usar ⌃❖⇧ + setas",
            ),
            (
                "gaze-pause-hidden",
                "Pausar a câmera com o painel escondido",
                "Quando você esconde o painel com ⌃❖B",
            ),
            (
                "gaze-warnings",
                "Avisos da câmera na dock",
                "Sem rosto, câmera não encontrada, calibre primeiro…",
            ),
        ):
            sw = make_switch(
                self._settings.get_boolean(key),
                lambda on, k=key: self._set_bool(k, on),
            )
            beh_group.add_row(make_row(name, desc, sw))
        self.append(
            make_section(
                "Comportamento",
                beh_group,
                footnote="As imagens da câmera são processadas neste computador e nunca são gravadas "
                "nem enviadas. Só os números da calibração ficam salvos.",
            )
        )

        self._refresh_status()
        self._refresh_cameras_async()

    def _draw_diagram(self, _area, cr, w: int, h: int) -> None:
        dark = self._ctx.theme_name == "dark"
        margin = self._settings.get_int("gaze-margin")

        # Camera lens at top center
        cr.arc(w / 2, 10, 4, 0, 2 * math.pi)
        cr.set_source_rgba(17 / 255, 19 / 255, 24 / 255, 1.0)
        cr.fill()
        cr.arc(w / 2, 10, 5.5, 0, 2 * math.pi)
        cr.set_line_width(1.5)
        cr.set_source_rgba(1, 1, 1, 0.5)
        cr.stroke()

        # Dashed margin rectangle
        pad = 10 + int(margin / 200.0 * 24)
        dw, dh = 108, 18
        dx, dy = (w - dw) / 2, 66
        _rounded_rect(cr, dx - pad, dy - pad * 0.7, dw + 2 * pad, dh + 1.4 * pad, 14)
        cr.set_dash([5.0, 4.0])
        cr.set_line_width(1.5)
        cr.set_source_rgba(1, 1, 1, 0.9)
        cr.stroke()
        cr.set_dash([])

        # Dock pill inside margin
        _rounded_rect(cr, dx, dy, dw, dh, 9)
        if dark:
            cr.set_source_rgba(20 / 255, 22 / 255, 28 / 255, 0.85)
        else:
            cr.set_source_rgba(1, 1, 1, 0.88)
        cr.fill_preserve()
        cr.set_line_width(1.0)
        cr.set_source_rgba(1, 1, 1, 0.35 if dark else 0.95)
        cr.stroke()

        # Gaze dot outside margin
        gx, gy = 203, 125
        cr.arc(gx, gy, 13, 0, 2 * math.pi)
        cr.set_source_rgba(62 / 255, 130 / 255, 247 / 255, 0.3)
        cr.fill()
        cr.arc(gx, gy, 7, 0, 2 * math.pi)
        cr.set_source_rgba(62 / 255, 130 / 255, 247 / 255, 1.0)
        cr.fill()

        # Labels with crisp drop shadow for legibility on bright wall areas
        cr.select_font_face("Inter", 0, 1)
        cr.set_font_size(10.5)
        for tx, ty, txt in (
            (156, 112, f"margem {margin} px"),
            (10, h - 10, "olhar saiu da margem → a dock vai até ele"),
        ):
            cr.set_source_rgba(0, 0, 0, 0.55)
            cr.move_to(tx, ty + 1)
            cr.show_text(txt)
            cr.set_source_rgba(1, 1, 1, 0.98)
            cr.move_to(tx, ty)
            cr.show_text(txt)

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
        detail = self._state.get("gaze_detail")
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
            cam_chip = ("green", "Câmera recebendo imagem")
        elif gaze == "no_camera":
            cam_chip = ("red", detail or "Câmera indisponível")
        else:
            cam_chip = ("gray", "Câmera parada")

        if gaze == "tracking":
            face_chip = ("green", "Rosto detectado")
        elif gaze == "no_face":
            face_chip = ("amber", "Sem rosto na câmera")
        elif gaze == "calibrating":
            face_chip = ("amber", "Calibrando…")
        else:
            face_chip = ("gray", "Rosto: desligado")

        if meta is not None:
            cal_chip = ("green", f"Calibrado · erro ~{meta.error_px} px")
        else:
            cal_chip = ("amber", "Sem calibração")

        for tone, text in (cam_chip, face_chip, cal_chip):
            chip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            chip.add_css_class("ponto-chip")
            chip.set_valign(Gtk.Align.CENTER)
            chip.append(make_dot(tone, small=True))
            chip.append(Gtk.Label(label=text))
            self._chips_box.append(chip)

        # Calibration section status
        for t in ("green", "amber", "red", "gray"):
            self._cal_dot.remove_css_class(t)
        if meta is not None:
            self._cal_dot.add_css_class("green")
            self._cal_title.set_label(f"Calibrado · erro ~{meta.error_px} px")
            self._cal_btn.set_label("Calibrar de novo")
            self._clear_btn.set_sensitive(True)
        else:
            self._cal_dot.add_css_class("amber")
            self._cal_title.set_label("Ainda não calibrado")
            self._cal_btn.set_label("Calibrar")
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
        self._ctx.flash_status("Calibração apagada")

    def _on_camera_changed(self, camera: str) -> None:
        try:
            self._ctx.cfg = set_config_value(self._ctx.config_path, "camera", camera)
            self._ctx.engine.reload()
            self._ctx.flash_status("Alterações aplicadas na hora")
        except ConfigError as exc:
            self._ctx.flash_status(str(exc))

    def _show_how_to(self) -> None:
        dialog = Adw.AlertDialog(
            heading="Usar a câmera na chamada ao mesmo tempo",
            body=HOW_TO_CAMERA_BODY,
        )
        dialog.add_response("ok", "Entendi")
        dialog.set_default_response("ok")
        dialog.present(self._ctx.window)

    def _set_bool(self, key: str, val: bool) -> None:
        self._settings.set_boolean(key, val)
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _set_str(self, key: str, val: str) -> None:
        self._settings.set_string(key, val)
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _set_int(self, key: str, val: int) -> None:
        self._settings.set_int(key, val)
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _set_double(self, key: str, val: float) -> None:
        self._settings.set_double(key, float(val))
        self._ctx.flash_status("Alterações aplicadas na hora")

    def on_theme_changed(self) -> None:
        self._diagram.queue_draw()
