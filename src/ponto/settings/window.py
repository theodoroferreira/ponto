"""Main Liquid Glass settings window (1180×760, undecorated, 6 sections)."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from .. import i18n
from ..config import Config, ConfigError, load_config
from ..i18n import from_wire, t
from ..store import load_assistants
from .control import PontoStatus, query_status, restart_engine, set_ponto_enabled
from .engine import EngineConnection
from .gsettings import interface_language, open_extension_settings, read_language
from .pages.models import ModelsPage
from .theme import TOKENS, build_css, resolve_theme_name
from .widgets import make_button, make_dot, make_svg_image, make_switch, set_svg_image

# id, key of its title, icon
SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("models", "nav.models", "key"),
    ("assistants", "nav.assistants", "sparkle"),
    ("dock", "nav.dock", "dock"),
    ("reading", "nav.reading", "reading"),
    ("gaze", "nav.gaze", "target"),
    ("general", "nav.general", "sliders"),
)


def config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "ponto"


def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


class AppContext:
    """Shared context passed to every page."""

    def __init__(self, window: SettingsWindow) -> None:
        self.window = window
        self.config_dir = config_dir()
        self.config_path = self.config_dir / "config.toml"
        self.gaze_path = self.config_dir / "gaze.json"
        i18n.use(interface_language())
        self.settings = open_extension_settings()
        i18n.use(interface_language(self.settings))
        self.cfg = self._load_cfg()
        self.engine = EngineConnection(
            runtime_dir() / "ponto.sock",
            on_state=window.on_engine_state,
            on_calibration=window.on_calibration_event,
            on_connected=window.on_engine_connected,
            dispatch=GLib.idle_add,
        )
        self.theme_name = "dark"
        self._model_listeners = []
        self._answer_model_listeners = []
        self._setting_ids: list[int] = []

    def _load_cfg(self) -> Config:
        try:
            assistants = load_assistants(self.config_dir)
            return load_config(self.config_path, assistants={a.id for a in assistants})
        except ConfigError:
            return Config()

    def flash_status(self, text: str) -> None:
        self.window.set_saved_status(text)

    def watch_setting(self, key: str, cb) -> None:
        self._setting_ids.append(self.settings.connect(f"changed::{key}", lambda *_a: cb()))

    def drop_listeners(self) -> None:
        """Forget the pages about to be replaced."""
        self._model_listeners.clear()
        self._answer_model_listeners.clear()
        for sig in self._setting_ids:
            self.settings.disconnect(sig)
        self._setting_ids.clear()

    def on_models_changed(self, cb) -> None:
        self._model_listeners.append(cb)

    def notify_models_changed(self, models: list[str]) -> None:
        for cb in self._model_listeners:
            cb(models)

    def on_answer_model_changed(self, cb) -> None:
        self._answer_model_listeners.append(cb)

    def notify_answer_model_changed(self, model: str) -> None:
        for cb in self._answer_model_listeners:
            cb(model)


class SettingsWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        app: Adw.Application,
        *,
        initial_section: str = "models",
        force_theme: str | None = None,
    ) -> None:
        super().__init__(application=app)
        self.set_default_size(1180, 760)
        self.set_size_request(920, 620)
        self.set_decorated(False)
        self.add_css_class("ponto-settings")

        self._force_theme = force_theme
        self._ctx = AppContext(self)
        self._language_pending = False
        self._interface = Gio.Settings.new("org.gnome.desktop.interface")
        self._css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            self._css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self._active_section = initial_section if any(s[0] == initial_section for s in SECTIONS) else "models"
        self._nav_buttons: dict[str, tuple[Gtk.Button, Gtk.Image, str]] = {}
        self._pages: dict[str, Gtk.Widget] = {}
        self._engine_connected = False
        self._engine_state: dict = {}
        self._ponto_status: PontoStatus | None = None
        self._toggling_ponto = False
        self._updating_switch = False

        self._apply_theme(notify_pages=False)
        self._build_ui()
        self._build_pages()
        self._select_section(self._active_section, force=True)

        self._ctx.settings.connect("changed::theme", lambda *_a: self._on_theme_setting_changed())
        if read_language(self._ctx.settings) is not None:
            self._ctx.settings.connect(
                "changed::language", lambda *_a: GLib.idle_add(self._on_language_changed)
            )
        self._interface.connect("changed::color-scheme", lambda *_a: self._apply_theme())
        self.connect("notify::visible-dialog", lambda *_a: self.apply_pending_language())
        self.connect("notify::is-active", self._on_window_active)
        self.connect("close-request", self._on_close_request)

        self._ctx.engine.start()
        self._refresh_ponto_status()

    # ---- theme -------------------------------------------------------------

    def _on_theme_setting_changed(self) -> None:
        self._force_theme = None
        self._apply_theme()

    def _resolve_theme(self) -> str:
        if self._force_theme in ("dark", "light"):
            return self._force_theme
        return resolve_theme_name(
            self._ctx.settings.get_string("theme"),
            self._interface.get_string("color-scheme"),
        )

    def _apply_theme(self, *, notify_pages: bool = True) -> None:
        name = self._resolve_theme()
        self._ctx.theme_name = name
        self._css_provider.load_from_string(build_css(name))
        sm = Adw.StyleManager.get_default()
        sm.set_color_scheme(
            Adw.ColorScheme.FORCE_LIGHT if name == "light" else Adw.ColorScheme.FORCE_DARK
        )
        tok = TOKENS[name]
        for sid, (_btn, img, icon_name) in self._nav_buttons.items():
            color = tok["text"] if sid == self._active_section else tok["text2"]
            set_svg_image(img, icon_name, color)
        if hasattr(self, "_saved_icon"):
            set_svg_image(self._saved_icon, "check", tok["text2"])
            set_svg_image(self._close_icon, "close", tok["text"])
        if notify_pages:
            for page in self._pages.values():
                if hasattr(page, "on_theme_changed"):
                    page.on_theme_changed()

    # ---- language ----------------------------------------------------------

    def _on_language_changed(self) -> bool:
        # Rebuilding would lose an edited prompt or cut an open dialog: wait for them.
        if self._current_has_unsaved() or self.get_visible_dialog() is not None:
            self._language_pending = True
        else:
            self._apply_language()
        return GLib.SOURCE_REMOVE

    def apply_pending_language(self) -> None:
        if self._language_pending:
            GLib.idle_add(self._on_language_changed)

    def _apply_language(self) -> None:
        """Rebuild the contents of the window, on the same section, in the chosen language."""
        self._language_pending = False
        code = interface_language(self._ctx.settings)
        if code == i18n.current():
            return
        i18n.use(code)
        for page in self._pages.values():
            if hasattr(page, "cleanup"):
                page.cleanup()
        self._ctx.drop_listeners()
        self._nav_buttons.clear()
        self._pages.clear()
        self._build_ui()
        self._build_pages()
        self._select_section(self._active_section, force=True)
        self._refresh_engine_card()
        self._notify_engine_state()

    # ---- layout ------------------------------------------------------------

    def _build_ui(self) -> None:
        self.set_title(t("window.title"))
        tok = TOKENS[self._ctx.theme_name]
        shell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        shell.add_css_class("ponto-shell")
        shell.set_hexpand(True)
        shell.set_vexpand(True)

        # ---- Sidebar (232px fixed width)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sidebar.add_css_class("ponto-sidebar")
        sidebar.set_size_request(232, -1)
        sidebar.set_hexpand(False)

        # Brand block (draggable)
        brand_handle = Gtk.WindowHandle()
        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        brand.set_halign(Gtk.Align.START)
        brand.set_margin_start(8)
        brand.set_margin_end(8)
        brand.set_margin_bottom(18)
        brand.set_valign(Gtk.Align.CENTER)

        icon_box = Gtk.Box()
        icon_box.add_css_class("ponto-brand-icon")
        icon_box.set_size_request(34, 34)
        icon_box.set_hexpand(False)
        icon_box.set_vexpand(False)
        icon_box.set_halign(Gtk.Align.START)
        icon_box.set_valign(Gtk.Align.CENTER)
        dot = Gtk.Box()
        dot.add_css_class("ponto-brand-dot")
        dot.set_size_request(10, 10)
        dot.set_halign(Gtk.Align.CENTER)
        dot.set_valign(Gtk.Align.CENTER)
        dot.set_margin_start(12)
        icon_box.append(dot)
        brand.append(icon_box)

        btext = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        btext.set_valign(Gtk.Align.CENTER)
        bt = Gtk.Label(label="Ponto", xalign=0.0)
        bt.add_css_class("ponto-brand-title")
        bs = Gtk.Label(label=t("window.subtitle"), xalign=0.0)
        bs.add_css_class("ponto-brand-sub")
        btext.append(bt)
        btext.append(bs)
        brand.append(btext)
        brand_handle.set_child(brand)
        sidebar.append(brand_handle)

        # Navigation items
        for sid, title, icon_name in SECTIONS:
            btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            btn_box.set_valign(Gtk.Align.CENTER)
            img = make_svg_image(icon_name, tok["text2"], 17)
            btn_box.append(img)
            btn_box.append(Gtk.Label(label=t(title), xalign=0.0))
            btn = Gtk.Button(child=btn_box)
            btn.add_css_class("ponto-nav")
            btn.connect("clicked", lambda _b, s=sid: self._request_section(s))
            sidebar.append(btn)
            self._nav_buttons[sid] = (btn, img, icon_name)

        spacer = Gtk.Box()
        spacer.set_vexpand(True)
        sidebar.append(spacer)

        # Engine / extension status card
        ecard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ecard.add_css_class("ponto-engine-card")
        ecard.set_margin_start(2)
        ecard.set_margin_end(2)

        erow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        erow.set_valign(Gtk.Align.CENTER)
        self._engine_dot = make_dot("gray", halo=True)
        self._engine_title = Gtk.Label(label=t("engine.checking"), xalign=0.0)
        self._engine_title.add_css_class("ponto-engine-title")
        self._engine_title.set_hexpand(True)
        self._engine_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._ponto_switch = make_switch(False, self._on_ponto_toggled, sensitive=False)
        self._ponto_switch.set_tooltip_text(t("engine.switch_tip"))
        erow.append(self._engine_dot)
        erow.append(self._engine_title)
        erow.append(self._ponto_switch)
        ecard.append(erow)

        self._engine_desc = Gtk.Label(
            label=t("engine.on_desc"),
            xalign=0.0,
            wrap=True,
            wrap_mode=Pango.WrapMode.WORD_CHAR,
            width_chars=22,
            max_width_chars=24,
        )
        self._engine_desc.add_css_class("ponto-engine-desc")
        ecard.append(self._engine_desc)

        self._restart_btn = make_button(t("engine.restart"), self._confirm_restart_engine, small=True)
        self._restart_btn.set_halign(Gtk.Align.START)
        ecard.append(self._restart_btn)
        sidebar.append(ecard)

        sidebar_clamp = Adw.Clamp(maximum_size=232, tightening_threshold=232)
        sidebar_clamp.set_hexpand(False)
        sidebar_clamp.set_child(sidebar)
        shell.append(sidebar_clamp)

        # ---- Right pane
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        right.set_hexpand(True)
        right.set_vexpand(True)

        # Draggable top bar
        top_handle = Gtk.WindowHandle()
        topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        topbar.add_css_class("ponto-topbar")
        topbar.set_valign(Gtk.Align.CENTER)
        top_spacer = Gtk.Box()
        top_spacer.set_hexpand(True)
        topbar.append(top_spacer)

        saved_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        saved_box.set_valign(Gtk.Align.CENTER)
        self._saved_icon = make_svg_image("check", tok["text2"], 13)
        self._saved_label = Gtk.Label(label=t("status.applied"))
        self._saved_label.add_css_class("ponto-saved-label")
        saved_box.append(self._saved_icon)
        saved_box.append(self._saved_label)
        topbar.append(saved_box)

        self._close_icon = make_svg_image("close", tok["text"], 12)
        close_btn = Gtk.Button(child=self._close_icon)
        close_btn.add_css_class("ponto-close")
        close_btn.set_valign(Gtk.Align.CENTER)
        close_btn.set_tooltip_text(t("window.close_tip"))
        close_btn.connect("clicked", lambda _b: self.close())
        topbar.append(close_btn)

        top_handle.set_child(topbar)
        right.append(top_handle)

        # Scrollable content area with stack
        self._scroll = Gtk.ScrolledWindow()
        self._scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroll.set_vexpand(True)
        self._scroll.set_hexpand(True)

        content_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content_wrap.set_margin_start(40)
        content_wrap.set_margin_end(40)
        content_wrap.set_margin_bottom(36)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self._stack.set_vhomogeneous(False)
        self._stack.set_size_request(-1, -1)
        clamp = Adw.Clamp(maximum_size=820, tightening_threshold=820)
        clamp.set_halign(Gtk.Align.START)
        clamp.set_hexpand(True)
        clamp.set_child(self._stack)
        content_wrap.append(clamp)

        self._scroll.set_child(content_wrap)
        right.append(self._scroll)
        shell.append(right)

        self.set_content(shell)

    @property
    def models_page(self) -> ModelsPage:
        """The one on screen: changing the language replaces it."""
        return self._models_page

    def _build_pages(self) -> None:
        self._models_page = ModelsPage(self._ctx)
        self._add_page("models", self._models_page)

        # Remaining 5 pages are populated in Stage 6; placeholders until then.
        for sid, title, _icon in SECTIONS[1:]:
            page = self._create_optional_page(sid, t(title))
            self._add_page(sid, page)

    def _create_optional_page(self, sid: str, title: str) -> Gtk.Widget:
        if sid == "assistants":
            try:
                from .pages.assistants import AssistantsPage

                return AssistantsPage(self._ctx, self._models_page.get_available_models())
            except ImportError:
                pass
        elif sid == "dock":
            try:
                from .pages.dock import DockPage

                return DockPage(self._ctx)
            except ImportError:
                pass
        elif sid == "reading":
            try:
                from .pages.reading import ReadingPage

                return ReadingPage(self._ctx)
            except ImportError:
                pass
        elif sid == "gaze":
            try:
                from .pages.gaze import GazePage

                return GazePage(self._ctx)
            except ImportError:
                pass
        elif sid == "general":
            try:
                from .pages.general import GeneralPage

                return GeneralPage(self._ctx)
            except ImportError:
                pass
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        lbl = Gtk.Label(label=title, xalign=0.0)
        lbl.add_css_class("ponto-page-title")
        box.append(lbl)
        return box

    def _add_page(self, sid: str, widget: Gtk.Widget) -> None:
        self._pages[sid] = widget
        self._stack.add_named(widget, sid)

    # ---- navigation & unsaved guard ---------------------------------------

    def _current_has_unsaved(self) -> bool:
        page = self._pages.get(self._active_section)
        return bool(page is not None and hasattr(page, "has_unsaved") and page.has_unsaved())

    def _request_section(self, sid: str) -> None:
        if sid == self._active_section:
            return
        if self._current_has_unsaved():
            self._confirm_discard_prompt(lambda: self._select_section(sid, force=True))
            return
        self._select_section(sid)

    def _select_section(self, sid: str, *, force: bool = False) -> None:
        if not force and sid == self._active_section:
            return
        prev = self._pages.get(self._active_section)
        if prev is not None and hasattr(prev, "discard_unsaved"):
            prev.discard_unsaved()
        self._active_section = sid
        if self._language_pending:
            self.apply_pending_language()
        self._stack.set_visible_child_name(sid)
        self._scroll.get_vadjustment().set_value(0)
        tok = TOKENS[self._ctx.theme_name]
        for s, (btn, img, icon_name) in self._nav_buttons.items():
            if s == sid:
                btn.add_css_class("active")
                set_svg_image(img, icon_name, tok["text"])
            else:
                btn.remove_css_class("active")
                set_svg_image(img, icon_name, tok["text2"])
        page = self._pages.get(sid)
        if page is not None and hasattr(page, "on_shown"):
            page.on_shown()

    def _confirm_discard_prompt(self, on_proceed) -> None:
        dialog = Adw.AlertDialog(
            heading=t("window.discard_heading"),
            body=t("window.discard_body"),
        )
        dialog.add_response("stay", t("window.discard_stay"))
        dialog.add_response("discard", t("window.discard_confirm"))
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("stay")

        def on_resp(_d, resp: str) -> None:
            if resp == "discard":
                on_proceed()

        dialog.connect("response", on_resp)
        dialog.present(self)

    def _on_close_request(self, _win) -> bool:
        if self._current_has_unsaved():
            def finish():
                page = self._pages.get(self._active_section)
                if page is not None and hasattr(page, "discard_unsaved"):
                    page.discard_unsaved()
                self._ctx.engine.stop()
                self.destroy()

            self._confirm_discard_prompt(finish)
            return True
        self._ctx.engine.stop()
        return False

    # ---- engine & extension status / toggle -------------------------------

    def set_saved_status(self, text: str) -> None:
        self._saved_label.set_label(text)

    def _on_window_active(self, _win, _pspec) -> None:
        if self.is_active() and not self._toggling_ponto:
            self._refresh_ponto_status()

    def _refresh_ponto_status(self) -> None:
        def worker() -> None:
            status = query_status()
            GLib.idle_add(self._apply_ponto_status, status)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_ponto_status(self, status: PontoStatus) -> bool:
        self._ponto_status = status
        self._refresh_engine_card()
        return GLib.SOURCE_REMOVE

    def _set_switch_state(self, active: bool, *, sensitive: bool) -> None:
        self._updating_switch = True
        try:
            self._ponto_switch.set_active(bool(active))
            self._ponto_switch.set_sensitive(bool(sensitive))
        finally:
            self._updating_switch = False

    def _on_ponto_toggled(self, active: bool) -> None:
        if self._updating_switch or self._toggling_ponto:
            return
        self._toggling_ponto = True
        self._ponto_switch.set_sensitive(False)
        self.set_saved_status(t("engine.turning_on") if active else t("engine.turning_off"))

        def worker() -> None:
            _ok, msg = set_ponto_enabled(active)
            status = query_status()
            GLib.idle_add(self._finish_ponto_toggle, status, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_ponto_toggle(self, status: PontoStatus, msg: str) -> bool:
        self._toggling_ponto = False
        self._ponto_status = status
        self.set_saved_status(msg)
        self._refresh_engine_card()
        return GLib.SOURCE_REMOVE

    def on_engine_connected(self, connected: bool) -> bool:
        self._engine_connected = connected
        self._refresh_engine_card()
        if not self._toggling_ponto:
            self._refresh_ponto_status()
        self._notify_engine_state()
        return GLib.SOURCE_REMOVE

    def on_engine_state(self, state: dict) -> bool:
        self._engine_state = state
        self._refresh_engine_card()
        self._notify_engine_state()
        return GLib.SOURCE_REMOVE

    def _notify_engine_state(self) -> None:
        for page in self._pages.values():
            if hasattr(page, "on_engine_state"):
                page.on_engine_state(self._engine_state, self._engine_connected)

    def on_calibration_event(self, msg: dict) -> bool:
        for page in self._pages.values():
            if hasattr(page, "on_calibration_event"):
                page.on_calibration_event(msg)
        return GLib.SOURCE_REMOVE

    def _refresh_engine_card(self) -> None:
        for tone in ("green", "amber", "red", "gray"):
            self._engine_dot.remove_css_class(tone)

        status = self._ponto_status
        can_toggle = not self._toggling_ponto
        err = from_wire(self._engine_state, "error")

        if status is not None and status.needs_relogin:
            self._set_switch_state(status.ext_enabled, sensitive=can_toggle)
            self._engine_dot.add_css_class("amber")
            self._engine_title.set_label(t("engine.relogin"))
            if status.ext_enabled:
                self._engine_desc.set_label(
                    t("engine.relogin_on_desc")
                )
            else:
                self._engine_desc.set_label(
                    t("engine.relogin_off_desc")
                )
            self._restart_btn.set_visible(self._engine_connected)
            return

        if status is not None and not status.ext_installed and not status.ext_known:
            self._set_switch_state(False, sensitive=False)
            self._engine_dot.add_css_class("gray")
            self._engine_title.set_label(t("engine.no_extension"))
            self._engine_desc.set_label(
                t("engine.no_extension_desc")
            )
            self._restart_btn.set_visible(self._engine_connected)
            return

        if status is not None and status.ext_error:
            self._set_switch_state(status.ext_enabled, sensitive=can_toggle)
            self._engine_dot.add_css_class("red")
            self._engine_title.set_label(t("engine.extension_error"))
            if status.ext_state == "OUT_OF_DATE":
                self._engine_desc.set_label(t("engine.extension_outdated_desc"))
            else:
                self._engine_desc.set_label(
                    t("engine.extension_error_desc")
                )
            self._restart_btn.set_visible(True)
            return

        if status is not None and not status.ext_enabled:
            self._set_switch_state(False, sensitive=can_toggle)
            self._engine_dot.add_css_class("gray")
            self._engine_title.set_label(t("engine.off"))
            if self._engine_connected:
                self._engine_desc.set_label(
                    t("engine.panel_off_desc")
                )
            else:
                self._engine_desc.set_label(
                    t("engine.off_desc")
                )
            self._restart_btn.set_visible(False)
            return

        self._set_switch_state(
            True if status is not None else self._engine_connected,
            sensitive=(status is not None) and can_toggle,
        )
        self._restart_btn.set_visible(True)

        if status is not None and status.user_extensions_disabled:
            self._engine_dot.add_css_class("amber")
            self._engine_title.set_label(t("engine.extensions_paused"))
            self._engine_desc.set_label(
                t("engine.extensions_paused_desc")
            )
        elif not self._engine_connected:
            self._engine_dot.add_css_class("red")
            self._engine_title.set_label(t("engine.stopped"))
            self._engine_desc.set_label(
                t("engine.stopped_desc")
            )
        elif err:
            self._engine_dot.add_css_class("red")
            self._engine_title.set_label(t("engine.error"))
            self._engine_desc.set_label(err)
        else:
            self._engine_dot.add_css_class("green")
            self._engine_title.set_label(t("engine.on"))
            self._engine_desc.set_label(
                t("engine.on_desc")
            )

    def _confirm_restart_engine(self) -> None:
        dialog = Adw.AlertDialog(
            heading=t("engine.restart_heading"),
            body=t("engine.restart_body"),
        )
        dialog.add_response("cancel", t("action.cancel"))
        dialog.add_response("restart", t("engine.restart_confirm"))
        dialog.set_response_appearance("restart", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")

        def on_resp(_d, resp: str) -> None:
            if resp != "restart":
                return
            self.set_saved_status(t("engine.restarting"))

            def worker() -> None:
                _ok, msg = restart_engine()
                status = query_status()
                GLib.idle_add(self._finish_restart, status, msg)

            threading.Thread(target=worker, daemon=True).start()

        dialog.connect("response", on_resp)
        dialog.present(self)

    def _finish_restart(self, status: PontoStatus, msg: str) -> bool:
        self._ponto_status = status
        self.set_saved_status(msg)
        self._refresh_engine_card()
        return GLib.SOURCE_REMOVE
