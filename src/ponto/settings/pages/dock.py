"""Page 3: Dock (live preview, drag/Alt+Arrow reorder, visibility toggles, proportions)."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GObject, Gtk  # noqa: E402

from ..theme import TOKENS
from ..widgets import (
    GroupBox,
    SegmentedControl,
    SliderRow,
    make_dot,
    make_page_header,
    make_row,
    make_section,
    make_svg_image,
    make_switch,
)

DOCK_META: dict[str, tuple[str, str]] = {
    "grip": ("Alça de mover", "Arrastar a dock; as setas ⌃❖⇧ também movem"),
    "assistant": ("Seletor de assistente ✦", "Abre o menu expandindo a dock"),
    "status": ("Status do motor", "Ponto colorido e estado (parado, ouvindo…)"),
    "gaze": ("Seguir o olhar", "Alvo · ⌃❖G"),
    "capture": ("Visível na captura", "Olho · mostra o painel em prints e gravações"),
    "ask": ("Perguntar", "Print + perguntar · ⌃❖↵"),
    "listen": ("Ouvir", "Liga e desliga a escuta · ⌃❖L"),
    "gear": ("Configurações", "Engrenagem que abre este app"),
}

DEFAULT_ORDER = list(DOCK_META.keys())
HEIGHT_PX = {"compact": 36, "standard": 44, "large": 52}


class DockPage(Gtk.Box):
    def __init__(self, app_ctx) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self._ctx = app_ctx
        self._settings = app_ctx.settings

        self.append(
            make_page_header(
                "Dock",
                "Escolha o que aparece na dock e em que ordem. Arraste pela alça para reordenar; "
                "a prévia muda na hora.",
            )
        )

        # ---- Live dock preview
        self._preview_bg = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self._preview_bg.add_css_class("ponto-wall-small")
        self._preview_bg.set_size_request(-1, 112)
        self._preview_bg.set_hexpand(True)
        self._preview_bg.set_vexpand(False)
        self._preview_bg.set_valign(Gtk.Align.START)

        self._preview_center = Gtk.CenterBox()
        self._preview_center.set_hexpand(True)
        self._preview_center.set_vexpand(False)
        self._preview_center.set_valign(Gtk.Align.CENTER)
        self._preview_dock = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        self._preview_dock.add_css_class("ponto-preview-dock")
        self._preview_dock.set_hexpand(False)
        self._preview_dock.set_vexpand(False)
        self._preview_dock.set_halign(Gtk.Align.CENTER)
        self._preview_dock.set_valign(Gtk.Align.CENTER)
        self._preview_center.set_center_widget(self._preview_dock)
        self._preview_bg.append(self._preview_center)
        self.append(self._preview_bg)

        # ---- Buttons group (reorderable + toggleable)
        self._items_group = GroupBox()
        self.append(
            make_section(
                "Botões",
                self._items_group,
                footnote="Os atalhos de teclado continuam valendo mesmo com o botão escondido. "
                "Sem a engrenagem, abra este app pelo menu de aplicativos.",
            )
        )

        # ---- Proportions
        prop_group = GroupBox()
        self._height_seg = SegmentedControl(
            [("compact", "Compacta"), ("standard", "Padrão"), ("large", "Grande")],
            self._settings.get_string("dock-height"),
            self._on_height,
        )
        prop_group.add_row(
            make_row("Altura", "Botões e texto acompanham", self._height_seg)
        )

        self._min_w_slider = SliderRow(
            "Largura mínima",
            "Ela cresce sozinha quando o status precisa",
            300,
            480,
            10,
            self._settings.get_int("dock-min-width"),
            lambda v: f"{int(v)} px",
            self._on_min_width,
        )
        prop_group.add_row(self._min_w_slider.widget)

        self._opacity_slider = SliderRow(
            "Opacidade do vidro",
            "Mais opaca lê melhor sobre fundos claros",
            30,
            95,
            1,
            self._settings.get_int("dock-opacity"),
            lambda v: f"{int(v)}%",
            self._on_opacity,
        )
        prop_group.add_row(self._opacity_slider.widget)

        self._hints_sw = make_switch(
            self._settings.get_boolean("dock-full-hints"),
            self._on_full_hints,
        )
        prop_group.add_row(
            make_row(
                "Atalho completo nos botões",
                "Mostra ⌃❖↵ em vez de só ↵ (a dock fica mais larga)",
                self._hints_sw,
            )
        )
        self.append(make_section("Proporções", prop_group))

        self._rebuild_items()
        self._rebuild_preview()

    def _tok(self) -> dict[str, str]:
        return TOKENS[self._ctx.theme_name]

    def _order(self) -> list[str]:
        saved = list(self._settings.get_strv("dock-order"))
        out = [i for i in saved if i in DOCK_META]
        for i in DEFAULT_ORDER:
            if i not in out:
                out.append(i)
        return out

    def _hidden(self) -> set[str]:
        return set(self._settings.get_strv("dock-hidden"))

    def _save_order(self, order: list[str]) -> None:
        self._settings.set_strv("dock-order", order)
        self._rebuild_items()
        self._rebuild_preview()
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _toggle_item(self, item_id: str, visible: bool) -> None:
        hidden = self._hidden()
        if visible:
            hidden.discard(item_id)
        else:
            hidden.add(item_id)
        self._settings.set_strv("dock-hidden", sorted(hidden))
        self._rebuild_preview()
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _move_item(self, item_id: str, delta: int) -> None:
        order = self._order()
        if item_id not in order:
            return
        idx = order.index(item_id)
        new_idx = max(0, min(len(order) - 1, idx + delta))
        if new_idx == idx:
            return
        order.insert(new_idx, order.pop(idx))
        self._save_order(order)

    def _move_before_or_after(self, source_id: str, target_id: str) -> None:
        if source_id == target_id:
            return
        order = self._order()
        if source_id not in order or target_id not in order:
            return
        order.remove(source_id)
        target_idx = order.index(target_id)
        order.insert(target_idx, source_id)
        self._save_order(order)

    def _rebuild_items(self) -> None:
        self._items_group.clear_rows()
        t = self._tok()
        order = self._order()
        hidden = self._hidden()

        for item_id in order:
            name, desc = DOCK_META[item_id]
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.add_css_class("ponto-row")
            row.add_css_class("compact")
            row.set_valign(Gtk.Align.CENTER)

            handle = Gtk.Button(child=make_svg_image("bars", t["text3"], 12))
            handle.add_css_class("ponto-icon-btn")
            handle.set_size_request(24, 32)
            handle.set_tooltip_text(f"Arrastar ou Alt+↑/↓ para reordenar {name}")
            handle.set_valign(Gtk.Align.CENTER)

            # Drag source on handle
            drag = Gtk.DragSource()
            drag.set_actions(Gdk.DragAction.MOVE)
            drag.connect(
                "prepare",
                lambda _src, _x, _y, iid=item_id: Gdk.ContentProvider.new_for_value(
                    GObject.Value(str, iid)
                ),
            )
            handle.add_controller(drag)

            # Keyboard Alt+Up / Alt+Down on handle
            key_ctrl = Gtk.EventControllerKey()

            def on_key(_ctrl, keyval, _keycode, state, iid=item_id):
                if state & Gdk.ModifierType.ALT_MASK:
                    if keyval == Gdk.KEY_Up:
                        self._move_item(iid, -1)
                        return True
                    if keyval == Gdk.KEY_Down:
                        self._move_item(iid, 1)
                        return True
                return False

            key_ctrl.connect("key-pressed", on_key)
            handle.add_controller(key_ctrl)

            # Drop target on row
            drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
            drop.connect(
                "drop",
                lambda _dt, val, _x, _y, tid=item_id: (
                    self._move_before_or_after(str(val), tid),
                    True,
                )[1],
            )
            row.add_controller(drop)

            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            text.set_hexpand(True)
            text.set_valign(Gtk.Align.CENTER)
            tl = Gtk.Label(label=name, xalign=0.0)
            tl.add_css_class("ponto-row-title")
            dl = Gtk.Label(label=desc, xalign=0.0)
            dl.add_css_class("ponto-row-desc")
            text.append(tl)
            text.append(dl)

            sw = make_switch(
                item_id not in hidden,
                lambda on, iid=item_id: self._toggle_item(iid, on),
            )

            row.append(handle)
            row.append(text)
            row.append(sw)
            self._items_group.add_row(row)

    def _rebuild_preview(self) -> None:
        while (child := self._preview_dock.get_first_child()) is not None:
            self._preview_dock.remove(child)
        t = self._tok()
        height_key = self._settings.get_string("dock-height")
        dock_h = HEIGHT_PX.get(height_key, 44)
        min_w = self._settings.get_int("dock-min-width")
        full = self._settings.get_boolean("dock-full-hints")
        opacity = self._settings.get_int("dock-opacity")
        self._preview_dock.set_size_request(min_w, dock_h)
        self._preview_dock.set_opacity(max(0.45, min(1.0, opacity / 75.0)))

        btn_h = 24 if height_key == "compact" else (34 if height_key == "large" else 28)
        asst_h = 26 if height_key == "compact" else (36 if height_key == "large" else 30)
        icon_s = 13 if height_key == "compact" else (17 if height_key == "large" else 15)

        hidden = self._hidden()
        added = 0
        for item_id in self._order():
            if item_id in hidden:
                continue
            if item_id == "ask" and added > 0:
                sep = Gtk.Box()
                sep.add_css_class("ponto-hairline")
                sep.set_size_request(1, max(14, btn_h - 10))
                sep.set_valign(Gtk.Align.CENTER)
                sep.set_margin_start(1)
                sep.set_margin_end(1)
                self._preview_dock.append(sep)
            widget = self._make_preview_item(item_id, t, btn_h, asst_h, icon_s, full)
            self._preview_dock.append(widget)
            added += 1

    def _make_preview_item(
        self, item_id: str, t: dict[str, str], btn_h: int, asst_h: int, icon_s: int, full: bool
    ) -> Gtk.Widget:
        if item_id == "grip":
            box = Gtk.Box()
            box.set_size_request(18, btn_h)
            box.set_valign(Gtk.Align.CENTER)
            box.set_halign(Gtk.Align.CENTER)
            box.append(make_svg_image("grip", t["text3"], icon_s))
            return box
        if item_id == "assistant":
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            box.add_css_class("ponto-preview-asst")
            box.set_size_request(-1, asst_h)
            box.set_valign(Gtk.Align.CENTER)
            box.append(make_svg_image("sparkle", t["accent"], 13))
            box.append(Gtk.Label(label="Mixed"))
            return box
        if item_id == "status":
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
            box.set_hexpand(True)
            box.set_valign(Gtk.Align.CENTER)
            box.set_margin_start(6)
            box.set_margin_end(8)
            box.append(make_dot("amber", halo=True))
            lbl = Gtk.Label(label="Ouvindo")
            lbl.add_css_class("ponto-engine-title")
            box.append(lbl)
            return box
        if item_id in ("gaze", "capture"):
            box = Gtk.CenterBox()
            box.add_css_class("ponto-preview-round")
            box.set_size_request(btn_h, btn_h)
            box.set_hexpand(False)
            box.set_valign(Gtk.Align.CENTER)
            img = make_svg_image("target" if item_id == "gaze" else "eye-off", t["text2"], icon_s)
            box.set_center_widget(img)
            return box
        if item_id in ("ask", "listen"):
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            box.add_css_class("ponto-preview-pill")
            box.set_size_request(-1, btn_h)
            box.set_hexpand(False)
            box.set_valign(Gtk.Align.CENTER)
            box.append(make_svg_image("chat" if item_id == "ask" else "mic", t["text2"], 13))
            txt = ("⌃❖↵" if full else "↵") if item_id == "ask" else ("⌃❖L" if full else "L")
            box.append(Gtk.Label(label=txt))
            return box
        # gear
        box = Gtk.CenterBox()
        box.set_size_request(btn_h, btn_h)
        box.set_hexpand(False)
        box.set_valign(Gtk.Align.CENTER)
        box.set_center_widget(make_svg_image("gear", t["text2"], icon_s))
        return box

    def _on_height(self, val: str) -> None:
        self._settings.set_string("dock-height", val)
        self._rebuild_preview()
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _on_min_width(self, val: float) -> None:
        self._settings.set_int("dock-min-width", int(val))
        self._rebuild_preview()
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _on_opacity(self, val: float) -> None:
        self._settings.set_int("dock-opacity", int(val))
        self._rebuild_preview()
        self._ctx.flash_status("Alterações aplicadas na hora")

    def _on_full_hints(self, on: bool) -> None:
        self._settings.set_boolean("dock-full-hints", on)
        self._rebuild_preview()
        self._ctx.flash_status("Alterações aplicadas na hora")

    def on_theme_changed(self) -> None:
        self._rebuild_items()
        self._rebuild_preview()
