"""Page 4: Leitura (preview, scrolling, voice scrolling, card appearance)."""

from __future__ import annotations

import math

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ..theme import TOKENS
from ..widgets import (
    GroupBox,
    SegmentedControl,
    SliderRow,
    make_hairline,
    make_page_header,
    make_row,
    make_section,
    make_switch,
)


def _rounded_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class ReadingPage(Gtk.Box):
    def __init__(self, app_ctx) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self._ctx = app_ctx
        self._settings = app_ctx.settings

        self.append(
            make_page_header(
                "Leitura",
                "Como o texto da resposta se mexe enquanto você lê e fala.",
            )
        )

        # ---- Top preview card
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        hero.add_css_class("ponto-group")
        hero.set_margin_top(0)
        hero.set_valign(Gtk.Align.CENTER)

        wall_wrap = Gtk.Box()
        wall_wrap.add_css_class("ponto-wall-inset")
        wall_wrap.set_margin_top(12)
        wall_wrap.set_margin_bottom(12)
        wall_wrap.set_margin_start(12)
        wall_wrap.set_size_request(308, 178)

        self._preview = Gtk.DrawingArea()
        self._preview.set_content_width(308)
        self._preview.set_content_height(178)
        self._preview.set_draw_func(self._draw_preview)
        wall_wrap.append(self._preview)
        hero.append(wall_wrap)

        htext = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        htext.set_valign(Gtk.Align.CENTER)
        htext.set_hexpand(True)
        htext.set_margin_end(20)
        ht = Gtk.Label(label="Linha de leitura", xalign=0.0)
        ht.add_css_class("ponto-row-title")
        hd = Gtk.Label(
            label="Com a rolagem automática, a frase que você está falando fica nesta altura do card. "
            "O que já foi lido sobe e esmaece.",
            xalign=0.0,
            wrap=True,
        )
        hd.add_css_class("ponto-row-desc")
        htext.append(ht)
        htext.append(hd)
        hero.append(htext)
        self.append(hero)

        # ---- Rolagem
        scroll_group = GroupBox()
        self._pointer_sw = make_switch(
            self._settings.get_boolean("scroll-pointer"),
            self._on_scroll_pointer,
        )
        scroll_group.add_row(
            make_row(
                "Rolar com mouse e touchpad",
                "Além de ⌃❖↑ / ↓, que sempre funcionam",
                self._pointer_sw,
            )
        )

        self._follow_sw = make_switch(
            self._settings.get_boolean("follow-speech"),
            self._on_follow_speech,
        )
        scroll_group.add_row(
            make_row(
                "Rolagem automática pela fala",
                "O texto acompanha o que você está lendo em voz alta",
                self._follow_sw,
                badge=("Beta", "accent"),
            )
        )

        # Only shown while the voice scrolling is on.
        self._follow_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._line_slider = SliderRow(
            "Altura da linha de leitura",
            "Perto do topo deixa o olho mais perto da câmera",
            10,
            60,
            1,
            self._settings.get_int("reading-line"),
            lambda v: "⅓" if int(v) == 33 else f"{int(v)}%",
            lambda v: (self._set_int("reading-line", int(v)), self._preview.queue_draw()),
            indent=True,
        )
        self._reaction_seg = SegmentedControl(
            [("smooth", "Suave"), ("normal", "Normal"), ("fast", "Rápida")],
            self._settings.get_string("follow-smoothness"),
            lambda v: self._set_str("follow-smoothness", v),
        )
        self._pause_sw = make_switch(
            self._settings.get_boolean("follow-pause"),
            lambda on: self._set_bool("follow-pause", on),
        )
        for row in (
            self._line_slider.widget,
            make_row(
                "Reação",
                "Quão rápido o texto anda quando você avança",
                self._reaction_seg,
                indent=True,
            ),
            make_row(
                "Pausar quando eu rolar",
                "Rolar à mão para a automática até a próxima resposta",
                self._pause_sw,
                indent=True,
            ),
        ):
            self._follow_rows.append(make_hairline())
            self._follow_rows.append(row)
        self._follow_rows.set_visible(self._follow_sw.get_active())
        scroll_group.add_row(self._follow_rows, hairline=False)
        self.append(make_section("Rolagem", scroll_group))

        # ---- Card da resposta
        card_group = GroupBox()
        self._more_sw = make_switch(
            self._settings.get_boolean("card-more"),
            lambda on: self._set_bool("card-more", on),
        )
        card_group.add_row(
            make_row(
                'Botão "mais abaixo"',
                "Aparece no fim do card quando há mais texto",
                self._more_sw,
            )
        )

        self._fade_sw = make_switch(
            self._settings.get_boolean("card-fade"),
            lambda on: (self._set_bool("card-fade", on), self._preview.queue_draw()),
        )
        card_group.add_row(
            make_row(
                "Esmaecer o fim do texto",
                "Degradê que indica que a resposta continua",
                self._fade_sw,
            )
        )

        self._width_seg = SegmentedControl(
            [("narrow", "Estreito"), ("wide", "Largo"), ("assistant", "Por assistente")],
            self._settings.get_string("card-width"),
            lambda v: self._set_str("card-width", v),
        )
        card_group.add_row(
            make_row(
                "Largura",
                '"Por assistente" usa o que cada um define',
                self._width_seg,
            )
        )

        self._font_slider = SliderRow(
            "Tamanho do texto",
            "No card estreito, +2 px",
            12,
            22,
            1,
            self._settings.get_int("card-font"),
            lambda v: f"{int(v)} px",
            lambda v: (self._set_int("card-font", int(v)), self._preview.queue_draw()),
        )
        card_group.add_row(self._font_slider.widget)

        self._opacity_slider = SliderRow(
            "Opacidade do card",
            "Também muda com ⌃❖= / −",
            40,
            100,
            1,
            self._settings.get_int("card-opacity"),
            lambda v: f"{int(v)}%",
            lambda v: (self._set_int("card-opacity", int(v)), self._preview.queue_draw()),
        )
        card_group.add_row(self._opacity_slider.widget)
        self.append(make_section("Card da resposta", card_group))

        # Keep opacity slider synced when user presses Ctrl+Super+= / -
        self._settings.connect(
            "changed::card-opacity",
            lambda *_a: (
                self._opacity_slider.set_value(self._settings.get_int("card-opacity")),
                self._preview.queue_draw(),
            ),
        )

    def _draw_preview(self, _area, cr, w: int, h: int) -> None:
        dark = self._ctx.theme_name == "dark"
        opacity = self._settings.get_int("card-opacity") / 100.0
        fade = self._settings.get_boolean("card-fade")
        pad = 14
        cw, ch = w - 2 * pad, h - 2 * pad

        # Glass card
        _rounded_rect(cr, pad, pad, cw, ch, 18)
        if dark:
            cr.set_source_rgba(15 / 255, 17 / 255, 23 / 255, max(0.45, opacity))
        else:
            cr.set_source_rgba(248 / 255, 249 / 255, 252 / 255, max(0.55, opacity))
        cr.fill_preserve()
        cr.set_line_width(1.0)
        if dark:
            cr.set_source_rgba(1, 1, 1, 0.16)
        else:
            cr.set_source_rgba(1, 1, 1, 0.85)
        cr.stroke()

        # Skeleton text lines. With voice scrolling on, the line being read
        # sits at the reading line and the ones already read are dimmed.
        follow = self._settings.get_boolean("follow-speech")
        percent = self._settings.get_int("reading-line") if follow else 33
        widths = (0.86, 0.92, 0.74, 0.88, 0.80, 0.60)
        ix = pad + 18
        avail = cw - 36
        top, bottom = pad + 16, pad + ch - 16
        reading_y = top + (bottom - top) * percent / 100
        for k in range(-5, 7):
            y = reading_y + k * 18
            if y - 4 < top - 1 or y + 4 > bottom + 1:
                continue
            _rounded_rect(cr, ix, y - 4, avail * widths[(k + 2) % len(widths)], 8, 4)
            if follow and k < 0:
                a = 0.25
            elif follow and k == 0:
                a = 0.95
            elif fade and y + 18 + 4 > bottom + 1:
                a = 0.28
            else:
                a = 0.65
            if dark:
                cr.set_source_rgba(0.95, 0.96, 0.99, a)
            else:
                cr.set_source_rgba(14 / 255, 17 / 255, 22 / 255, a)
            cr.fill()

        if not follow:
            return
        # Reading line accent bar on the left
        _rounded_rect(cr, pad + 6, reading_y - 8, 4, 16, 2)
        if dark:
            cr.set_source_rgba(62 / 255, 130 / 255, 247 / 255, 1.0)
        else:
            cr.set_source_rgba(31 / 255, 111 / 255, 235 / 255, 1.0)
        cr.fill()

    def _on_scroll_pointer(self, on: bool) -> None:
        self._set_bool("scroll-pointer", on)

    def _on_follow_speech(self, on: bool) -> None:
        self._set_bool("follow-speech", on)
        self._follow_rows.set_visible(on)
        self._preview.queue_draw()

    def _set_bool(self, key: str, val: bool) -> None:
        self._settings.set_boolean(key, val)
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _set_str(self, key: str, val: str) -> None:
        self._settings.set_string(key, val)
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _set_int(self, key: str, val: int) -> None:
        self._settings.set_int(key, val)
        self._ctx.flash_status("Alterações aplicadas na hora")

    def on_theme_changed(self) -> None:
        self._preview.queue_draw()
