"""Load the GNOME Shell extension's GSettings schema from its folder."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from gi.repository import Gio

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
        "Schema GSettings da extensão ponto@local não encontrado. Reinstale o Ponto ou rode ./install.sh."
    )
