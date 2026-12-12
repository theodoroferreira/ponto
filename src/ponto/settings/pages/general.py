"""Page 6: General (appearance, interface language, audio sources via pactl, silence debounce, résumé, language, compaction)."""

from __future__ import annotations

import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from ...config import RESUME_MAX_CHARS, ConfigError, resume_file
from ...i18n import available, grouped, localize, message_of, t
from ...store import set_config_value
from ..devices import list_audio_sources
from ..gsettings import read_language
from ..theme import normalize_theme_setting
from ..widgets import (
    GroupBox,
    SegmentedControl,
    SliderRow,
    ValueDropdown,
    make_button,
    make_page_header,
    make_row,
    make_section,
)

LANGUAGES: tuple[str, ...] = (
    "Python",
    "TypeScript",
    "JavaScript",
    "Go",
    "Rust",
    "Java",
    "C++",
    "C#",
    "Kotlin",
    "Swift",
    "SQL",
)

TOKEN_LIMITS: tuple[int, ...] = (20000, 35000, 50000, 75000, 100000, 150000)


def _pretty_path(path: Path) -> str:
    home = str(Path.home())
    s = str(path)
    if s.startswith(home):
        return "~" + s[len(home) :]
    return s


def _fmt_tokens(n: int) -> str:
    return t("general.tokens", n=grouped(n))


def _notes_label(path: str) -> str:
    return t("general.notes_limit", path=path, n=grouped(RESUME_MAX_CHARS))


class GeneralPage(Gtk.Box):
    def __init__(self, app_ctx) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self._ctx = app_ctx

        self.append(
            make_page_header(
                t("nav.general"),
                t("general.intro"),
            )
        )

        # ---- Appearance
        appearance_group = GroupBox()
        self._theme_seg = SegmentedControl(
            [
                ("auto", t("general.theme_auto")),
                ("light", t("general.theme_light")),
                ("dark", t("general.theme_dark")),
            ],
            normalize_theme_setting(self._ctx.settings.get_string("theme")),
            self._on_theme,
        )
        appearance_group.add_row(
            make_row(
                t("general.theme"),
                t("general.theme_desc"),
                self._theme_seg,
            )
        )
        self.append(make_section(t("general.appearance"), appearance_group))
        self._ctx.watch_setting("theme", self._sync_theme)

        # ---- Language
        language = read_language(self._ctx.settings)
        if language is not None:
            languages = available()
            if language not in dict(languages):
                language = "auto"
            language_group = GroupBox()
            language_group.add_row(
                make_row(
                    t("general.ui_language"),
                    t("general.ui_language_desc"),
                    ValueDropdown(
                        [("auto", t("general.ui_language_auto")), *languages],
                        language,
                        lambda v: self._ctx.settings.set_string("language", v),
                    ),
                )
            )
            self.append(make_section(t("general.language"), language_group))

        # ---- Audio
        audio_group = GroupBox()
        self._mic_dd = ValueDropdown(
            [("@DEFAULT_SOURCE@", t("general.mic_default"))],
            self._ctx.cfg.mic_source,
            lambda v: self._save_cfg("mic_source", v),
        )
        audio_group.add_row(
            make_row(
                t("general.mic"),
                t("general.mic_desc"),
                self._mic_dd,
            )
        )

        self._desktop_dd = ValueDropdown(
            [("@DEFAULT_MONITOR@", t("general.desktop_default"))],
            self._ctx.cfg.desktop_source,
            lambda v: self._save_cfg("desktop_source", v),
        )
        audio_group.add_row(
            make_row(
                t("general.desktop"),
                t("general.desktop_desc"),
                self._desktop_dd,
            )
        )

        # Silence slider restarts listening -> debounced 500 ms per plan.
        self._silence_slider = SliderRow(
            t("general.silence"),
            t("general.silence_desc"),
            300,
            2000,
            100,
            self._ctx.cfg.silence_ms,
            lambda v: f"{int(v)} ms",
            lambda v: self._save_cfg("silence_ms", int(v)),
            debounce_ms=500,
        )
        audio_group.add_row(self._silence_slider.widget)
        self.append(make_section(t("general.audio"), audio_group))

        # ---- Notes and context
        ctx_group = GroupBox()
        rpath = resume_file(self._ctx.cfg, self._ctx.config_dir)
        self._resume_sub = Gtk.Label(
            label=_notes_label(_pretty_path(rpath)),
            xalign=0.0,
            wrap=True,
        )
        self._resume_sub.add_css_class("ponto-mono-small")
        resume_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        resume_text.set_hexpand(True)
        rt = Gtk.Label(label=t("general.notes"), xalign=0.0)
        rt.add_css_class("ponto-row-title")
        resume_text.append(rt)
        resume_text.append(self._resume_sub)

        resume_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        resume_row.add_css_class("ponto-row")
        resume_row.set_valign(Gtk.Align.CENTER)
        resume_row.append(resume_text)
        resume_row.append(make_button(t("general.open"), self._open_resume))
        resume_row.append(make_button(t("general.choose"), self._choose_resume))
        ctx_group.add_row(resume_row)

        lang_opts = [(lang, lang) for lang in LANGUAGES]
        self._lang_dd = ValueDropdown(
            lang_opts,
            self._ctx.cfg.default_language,
            lambda v: self._save_cfg("default_language", v),
        )
        ctx_group.add_row(
            make_row(
                t("general.code_language"),
                t("general.code_language_desc"),
                self._lang_dd,
            )
        )

        lim_opts = [(str(n), _fmt_tokens(n)) for n in TOKEN_LIMITS]
        cur_lim = str(self._ctx.cfg.compact_token_limit)
        if all(k != cur_lim for k, _ in lim_opts):
            lim_opts.insert(0, (cur_lim, _fmt_tokens(self._ctx.cfg.compact_token_limit)))
        self._limit_dd = ValueDropdown(
            lim_opts,
            cur_lim,
            lambda v: self._save_cfg("compact_token_limit", int(v)),
        )
        ctx_group.add_row(
            make_row(
                t("general.compact"),
                t("general.compact_desc"),
                self._limit_dd,
            )
        )
        self.append(make_section(t("general.context"), ctx_group))

        self._refresh_audio_async()

    def _on_theme(self, value: str) -> None:
        self._ctx.settings.set_string("theme", value)
        self._ctx.flash_status(t("status.applied"))

    def _sync_theme(self) -> None:
        self._theme_seg.set_selected(
            normalize_theme_setting(self._ctx.settings.get_string("theme"))
        )

    def _refresh_audio_async(self) -> None:
        def worker() -> None:
            mics, monitors = list_audio_sources()
            GLib.idle_add(self._apply_audio, mics, monitors)

        threading.Thread(target=worker, name="ponto-audio-sources", daemon=True).start()

    def _apply_audio(
        self, mics: list[tuple[str, str]], monitors: list[tuple[str, str]]
    ) -> bool:
        self._mic_dd.set_options(mics, self._ctx.cfg.mic_source)
        self._desktop_dd.set_options(monitors, self._ctx.cfg.desktop_source)
        return GLib.SOURCE_REMOVE

    def on_shown(self) -> None:
        self._refresh_audio_async()

    def _save_cfg(self, key: str, value: str | int) -> None:
        try:
            self._ctx.cfg = set_config_value(self._ctx.config_path, key, value)
            self._ctx.engine.reload()
            self._ctx.flash_status(t("status.applied"))
        except ConfigError as exc:
            self._ctx.flash_status(localize(message_of(exc)))

    def _open_resume(self) -> None:
        path = resume_file(self._ctx.cfg, self._ctx.config_dir)
        if not path.exists():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(t("general.notes_template"), encoding="utf-8")
            except OSError as exc:
                self._ctx.flash_status(
                    t("general.create_failed", name=path.name, detail=exc.strerror)
                )
                return
        try:
            Gio.AppInfo.launch_default_for_uri(path.resolve().as_uri(), None)
        except Exception as exc:
            self._ctx.flash_status(t("general.open_failed", detail=exc))

    def _choose_resume(self) -> None:
        dialog = Gtk.FileDialog(title=t("general.choose_title"))
        flt = Gtk.FileFilter()
        flt.set_name(t("general.filter_text"))
        flt.add_pattern("*.md")
        flt.add_pattern("*.txt")
        flt_all = Gtk.FileFilter()
        flt_all.set_name(t("general.filter_all"))
        flt_all.add_pattern("*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        filters.append(flt_all)
        dialog.set_filters(filters)

        def on_done(d: Gtk.FileDialog, res) -> None:
            try:
                gfile = d.open_finish(res)
            except GLib.Error:
                return
            if gfile is None:
                return
            chosen = gfile.get_path()
            if not chosen:
                return
            pretty = _pretty_path(Path(chosen))
            self._save_cfg("resume_path", pretty)
            self._resume_sub.set_label(_notes_label(pretty))

        dialog.open(self._ctx.window, None, on_done)
