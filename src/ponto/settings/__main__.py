"""Launch the Ponto Settings GTK4 app: PYTHONPATH=<repo>/src /usr/bin/python3 -m ponto.settings"""

from __future__ import annotations

import argparse
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio  # noqa: E402

from .window import SettingsWindow


class SettingsApplication(Adw.Application):
    def __init__(
        self,
        *,
        section: str = "models",
        theme: str | None = None,
        non_unique: bool = False,
    ) -> None:
        flags = (
            Gio.ApplicationFlags.NON_UNIQUE
            if non_unique
            else Gio.ApplicationFlags.DEFAULT_FLAGS
        )
        super().__init__(application_id="local.ponto.Settings", flags=flags)
        self._section = section
        self._theme = theme
        self._window: SettingsWindow | None = None

    def do_activate(self) -> None:
        if self._window is None:
            self._window = SettingsWindow(
                self, initial_section=self._section, force_theme=self._theme
            )
        self._window.present()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ponto.settings", add_help=True)
    parser.add_argument(
        "--section",
        default="models",
        choices=("models", "assistants", "dock", "reading", "gaze", "general"),
    )
    parser.add_argument("--theme", default=None, choices=("dark", "light"))
    parser.add_argument("--non-unique", action="store_true")
    args, gtk_args = parser.parse_known_args(argv)
    app = SettingsApplication(
        section=args.section, theme=args.theme, non_unique=args.non_unique
    )
    return app.run([sys.argv[0], *gtk_args])


if __name__ == "__main__":
    raise SystemExit(main())
