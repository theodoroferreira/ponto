"""Page 2: Assistants (create, duplicate, delete, restore, edit metadata & prompts)."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from ...config import ConfigError
from ...i18n import localize, message_of, t
from ...store import (
    Assistant,
    builtin_assistant,
    load_assistants,
    save_assistants,
    slugify_assistant_id,
)
from ..theme import TOKENS
from ..widgets import (
    GroupBox,
    SegmentedControl,
    ValueDropdown,
    make_badge,
    make_button,
    make_ellipsized_label,
    make_hairline,
    make_page_header,
    make_row,
    make_svg_image,
    make_switch,
)


class AssistantsPage(Gtk.Box):
    def __init__(self, app_ctx, available_models: list[str]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self._ctx = app_ctx
        self._available_models = list(available_models)
        self._assistants: list[Assistant] = []
        self._selected_id: str = "tech-candidate"
        self._tab: str = "ask"
        self._draft_ask: str = ""
        self._draft_auto: str = ""
        self._prompt_dirty: bool = False
        self._loading_ui: bool = False
        self._name_timer_id: int = 0

        self.append(
            make_page_header(
                t("nav.assistants"),
                t("assistants.intro"),
            )
        )

        # Two-column layout: 230px list + editor
        cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        cols.set_hexpand(True)

        self._list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._list_box.set_size_request(230, -1)
        self._list_box.set_hexpand(False)
        cols.append(self._list_box)

        editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        editor.set_hexpand(True)

        # Metadata group (saves immediately)
        meta_group = GroupBox()
        self._name_entry = Gtk.Entry()
        self._name_entry.add_css_class("ponto-entry")
        self._name_entry.set_size_request(260, -1)
        self._name_entry.connect("changed", self._on_name_changed)
        meta_group.add_row(make_row(t("assistants.name"), "", self._name_entry))

        self._width_seg = SegmentedControl(
            [("narrow", t("width.narrow")), ("wide", t("width.wide")), ("answer", t("assistants.width_answer"))],
            "narrow",
            self._on_width_changed,
        )
        meta_group.add_row(
            make_row(
                t("assistants.width"),
                t("assistants.width_desc"),
                self._width_seg,
            )
        )

        self._model_dd = ValueDropdown(self._model_options(), "", self._on_model_changed)
        meta_group.add_row(
            make_row(
                t("assistants.model"),
                t("assistants.model_desc"),
                self._model_dd,
            )
        )

        self._menu_switch = make_switch(True, self._on_menu_toggled)
        meta_group.add_row(
            make_row(
                t("assistants.in_menu"),
                t("assistants.in_menu_desc"),
                self._menu_switch,
            )
        )
        editor.append(meta_group)

        # Prompt editor group (saves on the "Save prompt" button)
        prompt_group = GroupBox()
        phead = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        phead.add_css_class("ponto-prompt-header")
        phead.set_valign(Gtk.Align.CENTER)
        plbl = Gtk.Label(label=t("assistants.prompt"), xalign=0.0)
        plbl.add_css_class("ponto-row-title")
        plbl.set_hexpand(True)
        self._tab_seg = SegmentedControl(
            [("ask", t("assistants.tab_ask")), ("auto", t("assistants.tab_auto"))],
            "ask",
            self._on_tab_changed,
            compact=True,
        )
        phead.append(plbl)
        phead.append(self._tab_seg)
        prompt_group.add_row(phead, hairline=False)

        self._prompt_buf = Gtk.TextBuffer()
        self._prompt_buf.connect("changed", self._on_prompt_changed)
        self._prompt_view = Gtk.TextView(buffer=self._prompt_buf)
        self._prompt_view.add_css_class("ponto-prompt")
        self._prompt_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._prompt_view.set_top_margin(14)
        self._prompt_view.set_bottom_margin(14)
        self._prompt_view.set_left_margin(16)
        self._prompt_view.set_right_margin(16)

        pscroll = Gtk.ScrolledWindow()
        pscroll.set_min_content_height(176)
        pscroll.set_max_content_height(260)
        pscroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        pscroll.set_child(self._prompt_view)
        prompt_group.add_row(pscroll)

        pfoot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pfoot.add_css_class("ponto-prompt-footer")
        pfoot.set_valign(Gtk.Align.CENTER)
        pf_lbl = Gtk.Label(
            label=t("assistants.prompt_note"),
            xalign=0.0,
            wrap=True,
        )
        pf_lbl.set_hexpand(True)
        token_pill = Gtk.Label(label="{default_language}")
        token_pill.add_css_class("ponto-token-pill")
        pfoot.append(pf_lbl)
        pfoot.append(token_pill)
        prompt_group.add_row(pfoot)
        editor.append(prompt_group)

        # Action bar
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._restore_btn = make_button(t("assistants.restore"), self._restore_current, variant="outline")
        self._delete_btn = make_button(t("assistants.delete"), self._confirm_delete_current, variant="danger")
        self._dup_btn = make_button(t("assistants.duplicate"), self._duplicate_current, variant="outline")
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        self._save_btn = make_button(t("assistants.save_prompt"), self._save_prompt, variant="primary")

        actions.append(self._restore_btn)
        actions.append(self._delete_btn)
        actions.append(self._dup_btn)
        actions.append(spacer)
        actions.append(self._save_btn)
        editor.append(actions)

        cols.append(editor)
        self.append(cols)

        self._ctx.on_models_changed(self._on_models_updated)
        self._ctx.on_answer_model_changed(lambda _m: self._refresh_model_dropdown())

        self._reload_from_disk()

    def _tok(self) -> dict[str, str]:
        return TOKENS[self._ctx.theme_name]

    def _model_options(self) -> list[tuple[str, str]]:
        opts = [("", t("assistants.model_default", model=self._ctx.cfg.answer_model))]
        for m in self._available_models:
            opts.append((m, m))
        return opts

    def _on_models_updated(self, models: list[str]) -> None:
        self._available_models = list(models)
        self._refresh_model_dropdown()

    def _refresh_model_dropdown(self) -> None:
        cur = self._current()
        self._model_dd.set_options(self._model_options(), cur.model if cur else "")

    def _reload_from_disk(self) -> None:
        try:
            self._assistants = load_assistants(self._ctx.config_dir)
        except ConfigError as exc:
            self._ctx.flash_status(localize(message_of(exc)))
            self._assistants = []
        if not any(a.id == self._selected_id for a in self._assistants) and self._assistants:
            self._selected_id = self._assistants[0].id
        self._rebuild_list()
        self._load_current_into_editor()

    def _current(self) -> Assistant | None:
        for a in self._assistants:
            if a.id == self._selected_id:
                return a
        return self._assistants[0] if self._assistants else None

    def _rebuild_list(self) -> None:
        while (child := self._list_box.get_first_child()) is not None:
            self._list_box.remove(child)
        tok = self._tok()
        for a in self._assistants:
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            inner.set_valign(Gtk.Align.CENTER)
            inner.append(make_svg_image("sparkle", tok["accent"], 15))
            name_lbl = make_ellipsized_label(a.name, "ponto-row-title")
            name_lbl.set_hexpand(True)
            inner.append(name_lbl)
            inner.append(make_badge(t("assistants.badge_builtin") if a.builtin else t("assistants.badge_custom"), "muted"))

            btn = Gtk.Button(child=inner)
            btn.add_css_class("ponto-asst-item")
            if a.id == self._selected_id:
                btn.add_css_class("active")
            btn.connect("clicked", lambda _b, aid=a.id: self._request_select(aid))
            self._list_box.append(btn)

        add_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        add_box.set_valign(Gtk.Align.CENTER)
        add_box.append(make_svg_image("plus", tok["accent"], 15))
        add_box.append(Gtk.Label(label=t("assistants.new"), xalign=0.0))
        add_btn = Gtk.Button(child=add_box)
        add_btn.add_css_class("ponto-add-dashed")
        add_btn.set_margin_top(4)
        add_btn.connect("clicked", lambda _b: self._request_create())
        self._list_box.append(add_btn)

    def _load_current_into_editor(self) -> None:
        cur = self._current()
        if cur is None:
            return
        self._loading_ui = True
        try:
            self._name_entry.set_text(cur.name)
            self._width_seg.set_selected(cur.width)
            self._model_dd.set_options(self._model_options(), cur.model)
            self._menu_switch.set_active(cur.menu)
            self._draft_ask = cur.ask
            self._draft_auto = cur.auto
            self._prompt_dirty = False
            self._prompt_buf.set_text(self._draft_ask if self._tab == "ask" else self._draft_auto)
            self._restore_btn.set_visible(cur.builtin)
            self._delete_btn.set_visible(not cur.builtin)
            self._update_save_btn()
        finally:
            self._loading_ui = False

    def _update_save_btn(self) -> None:
        self._save_btn.set_sensitive(self._prompt_dirty)

    def has_unsaved(self) -> bool:
        return self._prompt_dirty

    def discard_unsaved(self) -> None:
        if self._prompt_dirty:
            self._prompt_dirty = False
            self._load_current_into_editor()

    def _request_select(self, aid: str) -> None:
        if aid == self._selected_id:
            return
        if self._prompt_dirty:
            self._ctx.window._confirm_discard_prompt(lambda: self._do_select(aid))
            return
        self._do_select(aid)

    def _do_select(self, aid: str) -> None:
        self._selected_id = aid
        self._rebuild_list()
        self._load_current_into_editor()
        self._ctx.window.apply_pending_language()

    def _persist(self, status: str | None = None) -> None:
        try:
            save_assistants(self._ctx.config_dir, self._assistants)
            self._ctx.engine.reload()
            self._ctx.flash_status(status or t("status.applied"))
        except ConfigError as exc:
            self._ctx.flash_status(localize(message_of(exc)))

    # ---- immediate metadata handlers --------------------------------------

    def _on_name_changed(self, entry: Gtk.Entry) -> None:
        if self._loading_ui:
            return
        if self._name_timer_id:
            GLib.source_remove(self._name_timer_id)
        self._name_timer_id = GLib.timeout_add(300, self._commit_name)

    def _commit_name(self) -> bool:
        self._name_timer_id = 0
        cur = self._current()
        if cur is None:
            return GLib.SOURCE_REMOVE
        new_name = self._name_entry.get_text().strip()
        if not new_name or new_name == cur.name:
            return GLib.SOURCE_REMOVE
        cur.name = new_name
        if not cur.builtin:
            cur.short = new_name.split()[0][:12]
        self._persist()
        self._rebuild_list()
        return GLib.SOURCE_REMOVE

    def _on_width_changed(self, width: str) -> None:
        if self._loading_ui:
            return
        cur = self._current()
        if cur is None:
            return
        cur.width = width
        self._persist()

    def _on_model_changed(self, model: str) -> None:
        if self._loading_ui:
            return
        cur = self._current()
        if cur is None:
            return
        cur.model = model
        self._persist()

    def _on_menu_toggled(self, active: bool) -> None:
        if self._loading_ui:
            return
        cur = self._current()
        if cur is None:
            return
        cur.menu = active
        self._persist()

    # ---- prompt buffer & save ---------------------------------------------

    def _buffer_text(self) -> str:
        start, end = self._prompt_buf.get_bounds()
        return self._prompt_buf.get_text(start, end, True)

    def _on_tab_changed(self, tab: str) -> None:
        if tab == self._tab:
            return
        if self._tab == "ask":
            self._draft_ask = self._buffer_text()
        else:
            self._draft_auto = self._buffer_text()
        self._tab = tab
        self._loading_ui = True
        try:
            self._prompt_buf.set_text(self._draft_ask if tab == "ask" else self._draft_auto)
        finally:
            self._loading_ui = False

    def _on_prompt_changed(self, _buf: Gtk.TextBuffer) -> None:
        if self._loading_ui:
            return
        cur = self._current()
        if cur is None:
            return
        text = self._buffer_text()
        if self._tab == "ask":
            self._draft_ask = text
        else:
            self._draft_auto = text
        self._prompt_dirty = self._draft_ask != cur.ask or self._draft_auto != cur.auto
        self._update_save_btn()
        if not self._prompt_dirty:
            self._ctx.window.apply_pending_language()

    def _save_prompt(self) -> None:
        cur = self._current()
        if cur is None:
            return
        if self._tab == "ask":
            self._draft_ask = self._buffer_text()
        else:
            self._draft_auto = self._buffer_text()
        cur.ask = self._draft_ask
        cur.auto = self._draft_auto
        self._prompt_dirty = False
        self._update_save_btn()
        self._persist(t("assistants.prompt_saved"))
        self._ctx.window.apply_pending_language()

    # ---- create / duplicate / delete / restore ----------------------------

    def _request_create(self) -> None:
        if self._prompt_dirty:
            self._ctx.window._confirm_discard_prompt(self._create_assistant)
            return
        self._create_assistant()

    def _create_assistant(self) -> None:
        existing = {a.id for a in self._assistants}
        base_name = t("assistants.new")
        aid = slugify_assistant_id(base_name, existing)
        new_a = Assistant(
            id=aid,
            name=base_name,
            short=t("assistants.new_short"),
            desc=t("assistants.new_desc"),
            width="narrow",
            model="",
            menu=True,
            ask=t("assistants.new_ask"),
            auto=t("assistants.new_auto"),
            builtin=False,
        )
        self._assistants.append(new_a)
        self._selected_id = aid
        self._persist(t("assistants.created"))
        self._rebuild_list()
        self._load_current_into_editor()
        self._ctx.window.apply_pending_language()

    def _duplicate_current(self) -> None:
        cur = self._current()
        if cur is None:
            return
        name = t("assistants.copy_name", name=cur.name)
        aid = slugify_assistant_id(name, {a.id for a in self._assistants})
        dup = Assistant(
            id=aid,
            name=name,
            short=name.split()[0][:12],
            desc=localize(cur.desc),
            width=cur.width,
            model=cur.model,
            menu=cur.menu,
            ask=self._draft_ask if self._prompt_dirty else cur.ask,
            auto=self._draft_auto if self._prompt_dirty else cur.auto,
            builtin=False,
        )
        self._assistants.append(dup)
        self._selected_id = aid
        self._prompt_dirty = False
        self._persist(t("assistants.duplicated"))
        self._rebuild_list()
        self._load_current_into_editor()
        self._ctx.window.apply_pending_language()

    def _restore_current(self) -> None:
        cur = self._current()
        if cur is None or not cur.builtin:
            return
        orig = builtin_assistant(cur.id)
        if orig is None:
            return
        idx = self._assistants.index(cur)
        self._assistants[idx] = orig
        self._prompt_dirty = False
        self._persist(t("assistants.restored"))
        self._rebuild_list()
        self._load_current_into_editor()
        self._ctx.window.apply_pending_language()

    def _confirm_delete_current(self) -> None:
        cur = self._current()
        if cur is None or cur.builtin:
            return
        dialog = Adw.AlertDialog(
            heading=t("assistants.delete_heading", name=cur.name),
            body=t("assistants.delete_body"),
        )
        dialog.add_response("cancel", t("action.cancel"))
        dialog.add_response("delete", t("action.delete"))
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")

        def on_resp(_d, resp: str) -> None:
            if resp != "delete":
                return
            self._assistants = [a for a in self._assistants if a.id != cur.id]
            self._selected_id = self._assistants[0].id if self._assistants else ""
            self._prompt_dirty = False
            self._persist(t("assistants.deleted"))
            self._rebuild_list()
            self._load_current_into_editor()
            self._ctx.window.apply_pending_language()

        dialog.connect("response", on_resp)
        dialog.present(self._ctx.window)

    def cleanup(self) -> None:
        if self._name_timer_id:
            GLib.source_remove(self._name_timer_id)
            self._name_timer_id = 0

    def on_theme_changed(self) -> None:
        self._rebuild_list()
