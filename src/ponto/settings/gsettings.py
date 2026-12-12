"""Load the GNOME Shell extension's GSettings schema from its folder."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from gi.repository import Gio, GLib

from ..i18n import available, resolve, t

SCHEMA_ID = "org.gnome.shell.extensions.ponto"


def _candidate_schema_dirs() -> list[Path]:
    dirs: list[Path] = []
    if env_dir := os.environ.get("PONTO_SCHEMA_DIR"):
        dirs.append(Path(env_dir))
    dirs.append(Path.home() / ".local/share/gnome-shell/extensions/ponto@local/schemas")
    dirs.append(Path("/usr/local/share/gnome-shell/extensions/ponto@local/schemas"))
    dirs.append(Path("/usr/share/gnome-shell/extensions/ponto@local/schemas"))
    # Repo fallback (when running directly from a checkout before install.sh).
    repo_schemas = Path(__file__).resolve().parents[3] / "extension/ponto@local/schemas"
    dirs.append(repo_schemas)
    return dirs


def read_language(settings: Gio.Settings) -> str | None:
    """The `language` setting; None while an older schema without it is still installed."""
    if not settings.props.settings_schema.has_key("language"):
        return None
    return settings.get_string("language")


def interface_language(settings: Gio.Settings | None = None) -> str:
    """Language to show: the chosen one or, by default, the system's."""
    chosen = read_language(settings) if settings is not None else None
    return resolve(chosen or "auto", GLib.get_language_names(), dict(available()))


def open_extension_settings() -> Gio.Settings:
    for d in _candidate_schema_dirs():
        compiled = d / "gschemas.compiled"
        xml = d / f"{SCHEMA_ID}.gschema.xml"
        if not compiled.exists() and xml.exists():
            try:
                subprocess.run(
                    ["glib-compile-schemas", str(d)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except (OSError, subprocess.CalledProcessError):
                continue
        if compiled.exists():
            src = Gio.SettingsSchemaSource.new_from_directory(
                str(d), Gio.SettingsSchemaSource.get_default(), False
            )
            schema = src.lookup(SCHEMA_ID, False)
            if schema is not None:
                return Gio.Settings.new_full(schema, None, None)
    raise RuntimeError(
        t("error.no_schema")
    )
