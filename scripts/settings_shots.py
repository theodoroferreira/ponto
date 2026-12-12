#!/usr/bin/python3
"""Capture PNG screenshots of all 6 Settings sections in dark and light themes.

Runs inside a separate headless GNOME Shell (1280x840) with a temporary config dir
and scripts/fake_engine.py so the user's real session and config are untouched.

Usage:
  /usr/bin/python3 scripts/settings_shots.py [--lang en] [output_dir]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SECTIONS = ("models", "assistants", "dock", "reading", "gaze", "general")
THEMES = ("dark", "light")


def _seed_temp_config(conf_dir: Path) -> None:
    ponto_dir = conf_dir / "ponto"
    ponto_dir.mkdir(parents=True, exist_ok=True)
    (ponto_dir / "config.toml").write_text(
        'answer_model = "gemini-3.8-flash"\n'
        'auto_model = "gemini-3.5-flash-lite"\n'
        'transcribe_model = "gemini-3.5-transcribe-live"\n'
        'transcribe_path = "transcribe-live"\n'
        'default_language = "Python"\n'
        "compact_token_limit = 50000\n"
        "silence_ms = 1200\n"
        'camera = "DroidCam"\n',
        encoding="utf-8",
    )
    (ponto_dir / "keys.json").write_text(
        json.dumps(
            {
                "version": 1,
                "keys": [
                    {
                        "id": "pessoal",
                        "name": "Pessoal",
                        "key": "AIzaDemoKey000000000000000007Qx2",
                        "active": True,
                        "status": "ok",
                        "tested_at": "2026-12-11T12:00:00",
                    },
                    {
                        "id": "trabalho",
                        "name": "Trabalho",
                        "key": "AIzaDemoKey11111111111111111m3Fd",
                        "active": False,
                        "status": "ok",
                        "tested_at": "2026-12-11T12:00:00",
                    },
                    {
                        "id": "antiga",
                        "name": "Antiga",
                        "key": "AIzaDemoKey22222222222222222Zp0a",
                        "active": False,
                        "status": "error",
                        "tested_at": "2026-12-11T12:00:00",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    os.chmod(ponto_dir / "keys.json", 0o600)
    (ponto_dir / "assistants.json").write_text(
        json.dumps(
            {
                "version": 1,
                "overrides": {},
                "custom": [
                    {
                        "id": "check",
                        "name": "Checagem de dados",
                        "short": "Checagem",
                        "desc": "Confere dados citados na conversa com a pauta.",
                        "width": "narrow",
                        "model": "",
                        "menu": True,
                        "ask": "Você acompanha uma entrevista ao vivo e confere dados citados na conversa com a pauta.\n\nResponda em português, frases curtas, para ler de relance.",
                        "auto": "Olhe só a última fala do entrevistado. Se não houver número, data ou afirmação verificável, responda exatamente: SKIP",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (ponto_dir / "gaze.json").write_text(
        json.dumps(
            {
                "version": 1,
                "width": 1920,
                "height": 1080,
                "created": "2026-12-11T12:00:00",
                "error_px": 120.0,
                "mean": [0.0] * 20,
                "std": [1.0] * 20,
                "weights": [[0.0, 0.0]] * 21,
            }
        ),
        encoding="utf-8",
    )


def _run_capture_worker(out_dir: Path) -> int:
    sys.path.insert(0, str(REPO / "src"))
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("Gsk", "4.0")
    from gi.repository import Adw, Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402

    from ponto.settings.gsettings import open_extension_settings
    from ponto.settings.window import SettingsWindow

    class ShotApp(Adw.Application):
        def __init__(self) -> None:
            super().__init__(
                application_id="local.ponto.SettingsShots",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )
            self._queue = [(th, sec) for th in THEMES for sec in SECTIONS]
            self._win: SettingsWindow | None = None

        def do_activate(self) -> None:
            try:
                if lang := os.environ.get("PONTO_SHOTS_LANG"):
                    open_extension_settings().set_string("language", lang)
                self._win = SettingsWindow(self, initial_section="models", force_theme="dark")
                self._win.present()
                GLib.timeout_add(700, self._step)
            except BaseException:
                import traceback

                traceback.print_exc()
                sys.exit(1)

        def _snapshot(self, path: Path) -> None:
            assert self._win is not None
            paintable = Gtk.WidgetPaintable.new(self._win)
            w = max(1180, paintable.get_intrinsic_width())
            h = max(760, paintable.get_intrinsic_height())
            snap = Gtk.Snapshot.new()
            paintable.snapshot(snap, float(w), float(h))
            node = snap.to_node()
            if node is None:
                raise RuntimeError(f"empty render node for {path.name}")
            renderer = Gsk.CairoRenderer.new()
            renderer.realize(None)
            rect = Graphene.Rect().init(0.0, 0.0, float(w), float(h))
            tex = renderer.render_texture(node, rect)
            tex.save_to_png(str(path))
            renderer.unrealize()

        def _step(self) -> bool:
            try:
                assert self._win is not None
                if not self._queue:
                    self._win._ctx.engine.stop()
                    self._win.destroy()
                    self.quit()
                    return GLib.SOURCE_REMOVE
                theme, section = self._queue.pop(0)
                self._win._force_theme = theme
                self._win._apply_theme(notify_pages=True)
                self._win._select_section(section, force=True)

                def snap_after_layout() -> bool:
                    try:
                        out = out_dir / f"settings-{theme}-{section}.png"
                        self._snapshot(out)
                        print(f"saved {out}", flush=True)
                        GLib.timeout_add(200, self._step)
                    except BaseException:
                        import traceback

                        traceback.print_exc()
                        sys.exit(1)
                    return GLib.SOURCE_REMOVE

                GLib.timeout_add(300, snap_after_layout)
                return GLib.SOURCE_REMOVE
            except BaseException:
                import traceback

                traceback.print_exc()
                sys.exit(1)

    app = ShotApp()
    return app.run([])


def _orchestrate(out_dir: Path, lang: str | None) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_root = Path(tempfile.mkdtemp(prefix="pshots."))
    rt_dir = tmp_root / "rt"
    cfg_dir = tmp_root / "cfg"
    schema_dir = tmp_root / "schemas"
    rt_dir.mkdir(mode=0o700)
    cfg_dir.mkdir(mode=0o700)
    shutil.copytree(REPO / "extension/ponto@local/schemas", schema_dir)
    subprocess.run(["glib-compile-schemas", str(schema_dir)], check=True)
    _seed_temp_config(cfg_dir)

    env = os.environ.copy()
    env["XDG_RUNTIME_DIR"] = str(rt_dir)
    env["XDG_CONFIG_HOME"] = str(cfg_dir)
    env["PONTO_SCHEMA_DIR"] = str(schema_dir)
    env["GSETTINGS_BACKEND"] = "memory"
    env["ADW_DISABLE_PORTAL"] = "1"
    env["GTK_A11Y"] = "none"
    env["PONTO_FAKE_CALIBRATED"] = "1"
    if lang:
        env["PONTO_SHOTS_LANG"] = lang

    engine_py = REPO / ".venv/bin/python"
    engine_proc = subprocess.Popen(
        [str(engine_py), str(REPO / "scripts/fake_engine.py")],
        cwd=str(REPO),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # Wait for fake engine socket
        sock = rt_dir / "ponto.sock"
        for _ in range(50):
            if sock.exists():
                break
            time.sleep(0.1)

        shell_cmd = (
            "gnome-shell --headless --virtual-monitor 1280x840 "
            "--wayland-display ponto-shots --mode=ubuntu >/dev/null 2>&1 & "
            "GPID=$!; "
            "for i in $(seq 1 40); do [ -S \"$XDG_RUNTIME_DIR/ponto-shots\" ] && break; sleep 0.25; done; "
            f"WAYLAND_DISPLAY=ponto-shots GDK_BACKEND=wayland /usr/bin/python3 {__file__} --worker {out_dir}; "
            "RC=$?; kill $GPID 2>/dev/null; wait $GPID 2>/dev/null || true; exit $RC"
        )
        res = subprocess.run(["dbus-run-session", "--", "bash", "-c", shell_cmd], env=env)
        return res.returncode
    finally:
        engine_proc.terminate()
        try:
            engine_proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            engine_proc.kill()
        shutil.rmtree(tmp_root, ignore_errors=True)


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        return _run_capture_worker(Path(sys.argv[2]))
    parser = argparse.ArgumentParser(description="Screenshots of every Settings section.")
    parser.add_argument("output_dir", nargs="?", type=Path)
    parser.add_argument("--lang", help="interface language, such as en or pt_BR (default: the system's)")
    args = parser.parse_args()
    return _orchestrate(args.output_dir or Path(tempfile.mkdtemp(prefix="ponto-shots-")), args.lang)


if __name__ == "__main__":
    raise SystemExit(main())
