"""Page 1: Models & keys (who answers, API keys, models & transcription path)."""

from __future__ import annotations

import datetime
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from ...config import ConfigError
from ...i18n import localize, message_of, t
from ...providers import PROVIDERS, get_provider, provider_of, reads_images
from ...store import ApiKey, load_keys, mask_key, save_keys, set_config_value, slugify_assistant_id
from ..modelsapi import list_models
from ..theme import TOKENS
from ..widgets import (
    GroupBox,
    SegmentedControl,
    ValueDropdown,
    make_badge,
    make_button,
    make_dot,
    make_ellipsized_label,
    make_logo_image,
    make_page_header,
    make_row,
    make_section,
    make_svg_image,
    set_logo_image,
)

TRANSCRIBE_MODELS = ("gemini-3.5-transcribe-live",)


class ModelsPage(Gtk.Box):
    def __init__(self, app_ctx) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=26)
        self._ctx = app_ctx
        self._keys: list[ApiKey] = []
        self._discovered: dict[str, list[str]] = {}  # provider -> models its key can use
        self._testing_ids: set[str] = set()
        self._icons_to_retheme: list[tuple[Gtk.Image, str, str]] = []
        # Whose keys are listed. It differs from the provider in use only while
        # the user is setting up one that has no working key yet.
        self._shown = provider_of(self._ctx.cfg.answer_model)
        self._switch_when_valid = ""  # id of the key that switches provider once tested
        self._last_models: dict[str, tuple[str, str]] = {}  # provider -> (answer, auto)

        self.append(
            make_page_header(
                t("nav.models"),
                t("models.intro"),
            )
        )

        # ---- Provider grid
        grid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        grid.set_homogeneous(True)
        self._cards: dict[str, tuple[Gtk.Button, Gtk.Image, Gtk.Box, Gtk.Label]] = {}
        for p in PROVIDERS:
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            logo = make_logo_image(p.id, self._tok()["text"])
            logo.set_halign(Gtk.Align.CENTER)
            logo.set_hexpand(True)
            avatar = Gtk.Box()
            avatar.add_css_class("ponto-provider-avatar")
            avatar.append(logo)
            avatar.set_hexpand(False)  # or the logo stretches it
            avatar.set_halign(Gtk.Align.START)
            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            tag_slot = Gtk.Box()
            tag_slot.set_valign(Gtk.Align.CENTER)
            top.append(avatar)
            top.append(spacer)
            top.append(tag_slot)
            body.append(top)

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            n_lbl = Gtk.Label(label=p.name, xalign=0.0)
            n_lbl.add_css_class("ponto-row-title")
            s_lbl = make_ellipsized_label(p.company, "ponto-row-desc")
            info.append(n_lbl)
            info.append(s_lbl)
            body.append(info)

            card = Gtk.Button(child=body)
            card.add_css_class("ponto-provider-card")
            card.connect("clicked", lambda _b, pid=p.id: self._choose_provider(pid))
            self._cards[p.id] = (card, logo, tag_slot, s_lbl)
            grid.append(card)
        self.append(make_section(t("models.who_answers"), grid))

        # ---- API keys of the shown provider
        self._keys_group = GroupBox()
        self._keys_section = make_section(
            t("keys.title"),
            self._keys_group,
            footnote=t("keys.note"),
        )
        self.append(self._keys_section)

        # ---- Answer models
        cfg = self._ctx.cfg
        answer_group = GroupBox()
        self._answer_dd = ValueDropdown(
            self._answer_options(), cfg.answer_model, self._on_answer_model, mono=True
        )
        self._auto_dd = ValueDropdown(
            self._auto_options(), cfg.auto_model, self._on_auto_model, mono=True
        )
        answer_group.add_row(
            make_row(t("models.ask"), t("models.ask_desc"), self._answer_dd)
        )
        answer_group.add_row(
            make_row(
                t("models.auto"),
                t("models.auto_desc"),
                self._auto_dd,
            )
        )
        self.append(make_section(t("models.answers"), answer_group))

        # ---- Transcription (Gemini only)
        transcribe_group = GroupBox()
        self._transcribe_dd = ValueDropdown(
            self._transcribe_options(), cfg.transcribe_model, self._on_transcribe_model, mono=True
        )
        self._path_seg = SegmentedControl(
            [("transcribe-live", "transcribe-live"), ("live-api", "live-api")],
            cfg.transcribe_path,
            self._on_transcribe_path,
            mono=True,
        )
        transcribe_group.add_row(
            make_row(t("models.transcription"), t("models.transcription_desc"), self._transcribe_dd)
        )
        transcribe_group.add_row(
            make_row(
                t("models.transcription_path"),
                t("models.transcription_path_desc"),
                self._path_seg,
            )
        )
        self.append(
            make_section(
                t("models.gemini_transcription"),
                transcribe_group,
                footnote=t("models.gemini_transcription_note"),
            )
        )

        self._load_keys_initial()

    def _tok(self) -> dict[str, str]:
        return TOKENS[self._ctx.theme_name]

    # ---- model lists -------------------------------------------------------

    def _models_of(self, provider: str) -> list[str]:
        return [*get_provider(provider).models, *self._discovered.get(provider, [])]

    @staticmethod
    def _as_options(*models: str) -> list[tuple[str, str]]:
        return [(m, m) for m in dict.fromkeys(models) if m]

    def _answer_options(self) -> list[tuple[str, str]]:
        cur = self._ctx.cfg.answer_model
        models = self._models_of(provider_of(cur))
        return self._as_options(cur, *filter(reads_images, models))

    def _auto_options(self) -> list[tuple[str, str]]:
        cfg = self._ctx.cfg
        return self._as_options(cfg.auto_model, *self._models_of(provider_of(cfg.answer_model)))

    def _transcribe_options(self) -> list[tuple[str, str]]:
        return self._as_options(
            self._ctx.cfg.transcribe_model, *TRANSCRIBE_MODELS, *self._models_of("gemini")
        )

    def get_available_models(self) -> list[str]:
        """Models an assistant can use to answer: those of every provider with a key."""
        out = [self._ctx.cfg.answer_model]
        for p in PROVIDERS:
            if self._has_key(p.id):
                out.extend(filter(reads_images, self._models_of(p.id)))
        return list(dict.fromkeys(out))

    def _refresh_model_dropdowns(self) -> None:
        cfg = self._ctx.cfg
        self._answer_dd.set_options(self._answer_options(), cfg.answer_model)
        self._auto_dd.set_options(self._auto_options(), cfg.auto_model)
        self._transcribe_dd.set_options(self._transcribe_options(), cfg.transcribe_model)
        self._ctx.notify_models_changed(self.get_available_models())

    # ---- provider ----------------------------------------------------------

    def _has_key(self, provider: str) -> bool:
        return self._active_key(provider) is not None

    def _active_key(self, provider: str) -> ApiKey | None:
        return next((k for k in self._keys if k.provider == provider and k.active), None)

    def _refresh_cards(self) -> None:
        in_use = provider_of(self._ctx.cfg.answer_model)
        for p in PROVIDERS:
            card, logo, tag_slot, sub = self._cards[p.id]
            active = p.id == in_use
            if active:
                card.add_css_class("active")
            else:
                card.remove_css_class("active")
            set_logo_image(logo, p.id, self._tok()["text"])
            sub.set_label(self._ctx.cfg.answer_model if active else p.company)
            while (child := tag_slot.get_first_child()) is not None:
                tag_slot.remove(child)
            if not self._has_key(p.id):
                tag_slot.append(make_badge(t("models.no_key_badge"), "muted"))
            elif active:
                tag_slot.append(make_badge(t("models.active_badge"), "accent"))
            card.set_tooltip_text(
                t("models.answers_now" if active else "models.answer_with", provider=p.name)
            )

    def _choose_provider(self, provider: str) -> None:
        self._shown = provider
        self._switch_when_valid = ""
        key = self._active_key(provider)
        if key is not None and key.status != "error":
            self._use_provider(provider)
        self._rebuild_keys()
        if key is None:
            self._open_add_dialog()
        elif key.status == "error" and provider != provider_of(self._ctx.cfg.answer_model):
            self._ctx.flash_status(t("keys.last_test_failed"))

    def _use_provider(self, provider: str) -> None:
        cfg = self._ctx.cfg
        current = provider_of(cfg.answer_model)
        if provider == current:
            return
        self._last_models[current] = (cfg.answer_model, cfg.auto_model)
        p = get_provider(provider)
        answer, auto = self._last_models.get(provider, (p.answer_model, p.auto_model))
        try:
            set_config_value(self._ctx.config_path, "answer_model", answer)
            self._ctx.cfg = set_config_value(self._ctx.config_path, "auto_model", auto)
        except ConfigError as exc:
            self._ctx.flash_status(localize(message_of(exc)))
            return
        self._ctx.engine.reload()
        self._refresh_model_dropdowns()
        self._refresh_cards()
        self._ctx.notify_answer_model_changed(answer)
        self._ctx.flash_status(t("models.answers_from_now", provider=p.name))

    # ---- keys --------------------------------------------------------------

    def _load_keys_initial(self) -> None:
        try:
            self._keys = load_keys(self._ctx.config_dir, import_env=True)
        except ConfigError as exc:
            self._ctx.flash_status(localize(message_of(exc)))
            self._keys = []
        self._rebuild_keys()

    def _shown_keys(self) -> list[ApiKey]:
        return [k for k in self._keys if k.provider == self._shown]

    def _rebuild_keys(self) -> None:
        self._refresh_cards()
        self._keys_group.clear_rows()
        self._icons_to_retheme.clear()
        tok = self._tok()
        p = get_provider(self._shown)
        self._keys_section.get_first_child().set_label(t("keys.title_of", provider=p.name).upper())

        keys = self._shown_keys()
        if not keys:
            empty = make_row(
                t("keys.none"),
                t("keys.none_desc", console=p.console, provider=p.name),
            )
            self._keys_group.add_row(empty)
        for k in keys:
            self._keys_group.add_row(self._build_key_row(k))

        add_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        add_box.set_valign(Gtk.Align.CENTER)
        plus_img = make_svg_image("plus", tok["accent"], 16)
        self._icons_to_retheme.append((plus_img, "plus", "accent"))
        add_box.append(plus_img)
        add_box.append(Gtk.Label(label=t("keys.add"), xalign=0.0))
        add_btn = Gtk.Button(child=add_box)
        add_btn.add_css_class("ponto-add-row")
        add_btn.connect("clicked", lambda _b: self._open_add_dialog())
        self._keys_group.add_row(add_btn)

    def _build_key_row(self, key: ApiKey) -> Gtk.Box:
        tok = self._tok()
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        row.add_css_class("ponto-row")
        row.set_valign(Gtk.Align.CENTER)

        radio = Gtk.Button()
        radio.add_css_class("ponto-radio")
        if key.active:
            radio.add_css_class("active")
            dot = Gtk.Box()
            dot.add_css_class("ponto-radio-dot")
            dot.set_halign(Gtk.Align.CENTER)
            dot.set_valign(Gtk.Align.CENTER)
            radio.set_child(dot)
        radio.set_valign(Gtk.Align.CENTER)
        radio.set_tooltip_text(t("keys.use", name=key.name))
        radio.connect("clicked", lambda _b, kid=key.id: self._select_key(kid))
        row.append(radio)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        info.set_hexpand(True)
        info.set_valign(Gtk.Align.CENTER)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name_lbl = Gtk.Label(label=key.name, xalign=0.0)
        name_lbl.add_css_class("ponto-row-title")
        top.append(name_lbl)
        if key.active:
            top.append(make_badge(t("keys.in_use"), "accent"))
        info.append(top)

        masked = Gtk.Label(label=mask_key(key.key), xalign=0.0)
        masked.add_css_class("ponto-mono")
        masked.add_css_class("ponto-row-desc")
        info.append(masked)
        row.append(info)

        # Status pill
        status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        status_box.set_valign(Gtk.Align.CENTER)
        if key.id in self._testing_ids:
            status_box.append(make_dot("amber", small=True))
            slbl = Gtk.Label(label=t("keys.testing"))
            slbl.add_css_class("ponto-status-amber")
        elif key.status == "ok":
            status_box.append(make_dot("green", small=True))
            slbl = Gtk.Label(label=t("keys.valid"))
            slbl.add_css_class("ponto-status-green")
        elif key.status == "error":
            status_box.append(make_dot("red", small=True))
            slbl = Gtk.Label(label=t("keys.refused"))
            slbl.add_css_class("ponto-status-red")
        else:
            status_box.append(make_dot("gray", small=True))
            slbl = Gtk.Label(label=t("keys.untested"))
            slbl.add_css_class("ponto-status-muted")
        status_box.append(slbl)
        row.append(status_box)

        test_btn = make_button(t("keys.test"), lambda kid=key.id: self._test_key(kid), small=False)
        test_btn.set_sensitive(key.id not in self._testing_ids)
        row.append(test_btn)

        # More menu (rename / delete)
        dots_img = make_svg_image("dots", tok["text2"], 16)
        self._icons_to_retheme.append((dots_img, "dots", "text2"))
        more_btn = Gtk.MenuButton(child=dots_img)
        more_btn.add_css_class("ponto-icon-btn")
        more_btn.set_valign(Gtk.Align.CENTER)
        more_btn.set_tooltip_text(t("keys.more", name=key.name))

        pop = Gtk.Popover()
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        pop_box.set_margin_top(6)
        pop_box.set_margin_bottom(6)
        pop_box.set_margin_start(6)
        pop_box.set_margin_end(6)

        def _make_pop_item(text: str, cb, danger: bool = False) -> Gtk.Button:
            b = Gtk.Button(label=text)
            b.add_css_class("ponto-nav")
            if danger:
                b.add_css_class("ponto-status-red")
            b.connect("clicked", lambda _w: (pop.popdown(), cb()))
            return b

        pop_box.append(_make_pop_item(t("action.rename"), lambda kid=key.id: self._open_rename_dialog(kid)))
        pop_box.append(
            _make_pop_item(t("action.delete"), lambda kid=key.id: self._delete_key(kid), danger=True)
        )
        pop.set_child(pop_box)
        more_btn.set_popover(pop)
        row.append(more_btn)
        return row

    def _persist_keys(self) -> None:
        save_keys(self._ctx.config_dir, self._keys)
        self._ctx.engine.reload()
        self._ctx.flash_status(t("status.applied"))

    def _select_key(self, kid: str) -> None:
        changed = False
        for k in self._shown_keys():
            want = k.id == kid
            if k.active != want:
                k.active = want
                changed = True
        if changed:
            self._persist_keys()
            self._rebuild_keys()

    def _test_key(self, kid: str) -> None:
        target = next((k for k in self._keys if k.id == kid), None)
        if target is None or kid in self._testing_ids:
            return
        secret, provider = target.key, target.provider
        self._testing_ids.add(kid)
        self._rebuild_keys()

        def worker() -> None:
            res = list_models(secret, provider)
            GLib.idle_add(self._on_test_done, kid, res)

        threading.Thread(target=worker, name="ponto-key-test", daemon=True).start()

    def _on_test_done(self, kid: str, res) -> bool:
        page = self._ctx.window.models_page
        if page is not self:  # rebuilt in another language; this one's key list is stale
            return page._on_test_done(kid, res)
        self._testing_ids.discard(kid)
        target = next((k for k in self._keys if k.id == kid), None)
        if target is not None:
            target.status = "ok" if res.ok else "error"
            target.tested_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            save_keys(self._ctx.config_dir, self._keys)
        if res.ok and res.models and target is not None:
            self._discovered[target.provider] = res.models
            self._refresh_model_dropdowns()
            self._ctx.flash_status(t("keys.test_ok", n=len(res.models)))
        elif not res.ok:
            self._ctx.flash_status(localize(res.error) if res.error else t("keys.test_refused"))
        if kid == self._switch_when_valid:
            self._switch_when_valid = ""
            if res.ok and target is not None:
                self._use_provider(target.provider)
        self._rebuild_keys()
        return GLib.SOURCE_REMOVE

    def _open_add_dialog(self) -> None:
        p = get_provider(self._shown)
        dialog = Adw.AlertDialog(
            heading=t("keys.add_heading", provider=p.name),
            body=t("keys.add_body"),
        )
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        form.set_size_request(360, -1)

        name_entry = Gtk.Entry(placeholder_text=t("keys.name_hint"))
        name_entry.add_css_class("ponto-entry")
        key_entry = Gtk.PasswordEntry()
        key_entry.set_property("placeholder-text", p.key_hint)
        key_entry.set_show_peek_icon(True)
        form.append(name_entry)
        form.append(key_entry)
        dialog.set_extra_child(form)

        dialog.add_response("cancel", t("action.cancel"))
        dialog.add_response("add", t("action.add"))
        dialog.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("add")

        def on_resp(_d, resp: str) -> None:
            if resp != "add":
                return
            secret = key_entry.get_text().strip()
            if not secret:
                return
            name = name_entry.get_text().strip() or t(
                "keys.default_name", n=len(self._shown_keys()) + 1
            )
            kid = slugify_assistant_id(name, {k.id for k in self._keys})
            old = self._active_key(p.id)
            needed = old is None or old.status == "error"
            if needed and old is not None:
                old.active = False
            self._keys.append(
                ApiKey(id=kid, name=name, key=secret, active=needed, provider=p.id)
            )
            if needed and p.id != provider_of(self._ctx.cfg.answer_model):
                self._switch_when_valid = kid
            self._persist_keys()
            self._refresh_model_dropdowns()
            self._rebuild_keys()
            self._test_key(kid)

        dialog.connect("response", on_resp)
        dialog.present(self._ctx.window)

    def _open_rename_dialog(self, kid: str) -> None:
        target = next((k for k in self._keys if k.id == kid), None)
        if target is None:
            return
        dialog = Adw.AlertDialog(heading=t("keys.rename_heading"))
        entry = Gtk.Entry(text=target.name)
        entry.add_css_class("ponto-entry")
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", t("action.cancel"))
        dialog.add_response("save", t("action.save"))
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")

        def on_resp(_d, resp: str) -> None:
            if resp != "save":
                return
            new_name = entry.get_text().strip()
            if new_name:
                target.name = new_name
                save_keys(self._ctx.config_dir, self._keys)
                self._rebuild_keys()

        dialog.connect("response", on_resp)
        dialog.present(self._ctx.window)

    def _delete_key(self, kid: str) -> None:
        target = next((k for k in self._keys if k.id == kid), None)
        if target is None:
            return
        self._keys.remove(target)
        others = [k for k in self._keys if k.provider == target.provider]
        if target.active and others:
            others[0].active = True
        self._persist_keys()
        self._refresh_model_dropdowns()
        self._rebuild_keys()

    # ---- models ------------------------------------------------------------

    def _save_cfg(self, key: str, value: str) -> None:
        try:
            self._ctx.cfg = set_config_value(self._ctx.config_path, key, value)
            self._ctx.engine.reload()
            self._ctx.flash_status(t("status.applied"))
        except ConfigError as exc:
            self._ctx.flash_status(localize(message_of(exc)))

    def _on_answer_model(self, model: str) -> None:
        self._save_cfg("answer_model", model)
        self._refresh_cards()
        self._ctx.notify_answer_model_changed(model)

    def _on_auto_model(self, model: str) -> None:
        self._save_cfg("auto_model", model)

    def _on_transcribe_model(self, model: str) -> None:
        self._save_cfg("transcribe_model", model)

    def _on_transcribe_path(self, path: str) -> None:
        self._save_cfg("transcribe_path", path)

    def on_theme_changed(self) -> None:
        self._rebuild_keys()
