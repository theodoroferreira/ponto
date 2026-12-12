import asyncio
import json
import urllib.error
from io import BytesIO

import pytest

from ponto.providers import PROVIDERS
from ponto.server import SocketServer
from ponto.settings.engine import EngineConnection
from ponto.settings.logos import logo_svg
from ponto.settings.modelsapi import list_models
from ponto.settings.theme import (
    THEME_OPTIONS,
    TOKENS,
    build_css,
    normalize_theme_setting,
    resolve_theme_name,
)


def test_theme_tokens_and_css():
    assert set(TOKENS) == {"dark", "light"}
    assert THEME_OPTIONS == ("auto", "light", "dark")
    for name in ("dark", "light"):
        css = build_css(name)
        assert TOKENS[name]["accent"] in css
        assert "border-radius: 20px" in css
    assert normalize_theme_setting("auto") == "auto"
    assert normalize_theme_setting("light") == "light"
    assert normalize_theme_setting("dark") == "dark"
    assert normalize_theme_setting("unknown") == "auto"
    assert resolve_theme_name("dark", "prefer-light") == "dark"
    assert resolve_theme_name("light", "prefer-dark") == "light"
    assert resolve_theme_name("auto", "prefer-dark") == "dark"
    assert resolve_theme_name("auto", "prefer-light") == "light"
    assert resolve_theme_name("auto", "default") == "light"


def test_list_models_sends_key_only_in_header_never_in_url():
    seen = {}

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(
                {
                    "models": [
                        {"name": "models/gemini-2.5-flash"},
                        {"name": "models/gemini-3.8-flash"},
                        {"name": "models/text-embedding-004"},
                    ]
                }
            ).encode("utf-8")

    def fake_open(req, timeout=10):
        seen["url"] = req.full_url
        seen["headers"] = {k.lower(): v for k, v in req.header_items()}
        return FakeResp()

    secret = "AIzaTestSecretHeaderOnly9999"
    res = list_models(secret, opener=fake_open)
    assert res.ok is True
    assert secret not in seen["url"]
    assert seen["headers"].get("x-goog-api-key") == secret
    assert "gemini-3.8-flash" in res.models
    assert "gemini-2.5-flash" in res.models


def test_list_models_error_never_leaks_key():
    secret = "AIzaSecretThatMustNotLeak777"

    def fake_open(req, timeout=10):
        raise urllib.error.HTTPError(
            req.full_url, 403, f"Forbidden for {secret}", {}, BytesIO(b"{}")
        )

    res = list_models(secret, opener=fake_open)
    assert res.ok is False
    assert secret not in res.error
    assert res.models == []


def test_list_models_error_translates_on_display():
    from ponto import i18n

    def fake_open(req, timeout=10):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, BytesIO(b"{}"))

    i18n.use("en")
    try:
        empty = list_models("   ", opener=fake_open)
        refused = list_models("AIzaKey", opener=fake_open)
        i18n.use("pt_BR")
        assert i18n.localize(empty.error) == "Chave vazia"
        assert i18n.localize(refused.error) == "Chave recusada (HTTP 401)"
    finally:
        i18n.use("en")


@pytest.mark.parametrize(
    ("provider", "host", "header", "value", "ids", "kept"),
    [
        (
            "claude",
            "api.anthropic.com",
            "x-api-key",
            "SECRET",
            ["claude-opus-5-5", "claude-haiku-5-5"],
            ["claude-opus-5-5", "claude-haiku-5-5"],
        ),
        (
            "chatgpt",
            "api.openai.com",
            "authorization",
            "Bearer SECRET",
            [
                "gpt-6.2-sol",
                "gpt-live-transcribe",
                "gpt-4o-audio-preview",
                "gpt-image-2",
                "text-embedding-3-small",
                "gpt-realtime",
                "gpt-3.5-turbo-instruct",
            ],
            ["gpt-6.2-sol"],
        ),
        (
            "deepseek",
            "api.deepseek.com",
            "authorization",
            "Bearer SECRET",
            ["deepseek-flash", "deepseek-v4-pro"],
            ["deepseek-v4-pro", "deepseek-flash"],
        ),
    ],
)
def test_list_models_per_provider(provider, host, header, value, ids, kept):
    seen = {}

    def fake_open(req, timeout=10):
        seen["req"] = req
        return BytesIO(json.dumps({"data": [{"id": i} for i in ids]}).encode())

    res = list_models("SECRET", provider, opener=fake_open)
    req = seen["req"]
    assert res.ok and res.models == kept
    assert req.host == host and "SECRET" not in req.full_url
    assert {k.lower(): v for k, v in req.header_items()}[header] == value


def test_every_provider_has_a_logo():
    for p in PROVIDERS:
        svg = logo_svg(p.id, "#123456")
        assert svg.startswith(b"<svg") and b"currentColor" not in svg
    assert b"#123456" in logo_svg("chatgpt", "#123456")


async def test_engine_connection_sends_settings_hello_and_receives_state(tmp_path):
    got = []
    panel_counts = []

    async def on_msg(m):
        got.append(m)

    async def on_connect(reply):
        await reply({"type": "state", "listening": False, "panel": False, "error": None})

    async def on_clients(n):
        panel_counts.append(n)

    sock = tmp_path / "ponto.sock"
    srv = SocketServer(sock, on_msg, on_connect=on_connect, on_clients=on_clients)
    await srv.start()

    states = []
    conn = EngineConnection(
        sock,
        on_state=states.append,
        on_connected=lambda c: None,
        dispatch=lambda fn, *a: fn(*a),
        reconnect_s=0.1,
    )
    conn.start()
    try:
        for _ in range(50):
            if states and srv.panel_count == 0:
                break
            await asyncio.sleep(0.02)
        assert states and states[-1]["type"] == "state"
        assert srv.panel_count == 0  # settings role does not count as a panel

        conn.reload()
        conn.ui("calibrate")
        for _ in range(50):
            if len(got) >= 2:
                break
            await asyncio.sleep(0.02)
        assert {"type": "reload"} in got
        assert {"type": "ui", "action": "calibrate"} in got
    finally:
        conn.stop()
        await srv.close()


def test_parse_cameras_audio_sources_and_calibration_meta(tmp_path):
    from ponto.settings.devices import (
        parse_audio_sources,
        parse_cameras,
        read_calibration_meta,
    )

    pw = [
        {
            "info": {
                "props": {
                    "media.class": "Video/Source",
                    "node.name": "v4l2_input.pci-0000",
                    "node.description": "DroidCam",
                }
            }
        },
        {
            "info": {
                "props": {
                    "media.class": "Audio/Source",
                    "node.name": "alsa_mic",
                    "node.description": "Mic",
                }
            }
        },
    ]
    assert parse_cameras(pw) == [("DroidCam", "DroidCam")]

    pactl = [
        {"name": "alsa_input.usb", "description": "Headset Mic", "monitor_source": False},
        {"name": "alsa_output.pci.monitor", "description": "Monitor of Built-in Audio", "monitor_source": True},
    ]
    mics, monitors = parse_audio_sources(pactl)
    assert ("@DEFAULT_SOURCE@", "System default") == mics[0]
    assert ("alsa_input.usb", "Headset Mic") in mics
    assert ("@DEFAULT_MONITOR@", "Default output (monitor)") == monitors[0]
    assert ("alsa_output.pci.monitor", "Monitor of Built-in Audio") in monitors

    gaze_file = tmp_path / "gaze.json"
    assert read_calibration_meta(gaze_file) is None
    gaze_file.write_text(
        json.dumps({"version": 1, "width": 1920, "height": 1080, "created": "2026-12-11", "error_px": 118.4}),
        encoding="utf-8",
    )
    meta = read_calibration_meta(gaze_file)
    assert meta is not None and meta.error_px == 118 and meta.width == 1920


def test_control_parse_and_query_status(tmp_path):
    from ponto.settings.control import (
        CmdResult,
        parse_extension_info,
        query_status,
        set_ponto_enabled,
    )

    assert parse_extension_info("ponto@local\n  Enabled: Yes\n  State: ACTIVE\n") == (True, "ACTIVE")
    assert parse_extension_info("ponto@local\n  Enabled: No\n  State: INITIALIZED\n") == (False, "INITIALIZED")

    ext_dir = tmp_path / "ponto@local"
    ext_dir.mkdir()
    (ext_dir / "metadata.json").write_text("{}", encoding="utf-8")

    # Known & active
    def run_active(argv):
        if argv[:2] == ["gnome-extensions", "info"]:
            return CmdResult(0, "ponto@local\n  Enabled: Yes\n  State: ACTIVE\n")
        if argv[:3] == ["gsettings", "get", "org.gnome.shell"] and argv[3] == "enabled-extensions":
            return CmdResult(0, "['ponto@local']\n")
        if argv[:3] == ["gsettings", "get", "org.gnome.shell"] and argv[3] == "disable-user-extensions":
            return CmdResult(0, "false\n")
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return CmdResult(0, "active\n")
        if argv[:3] == ["systemctl", "--user", "is-enabled"]:
            return CmdResult(0, "enabled\n")
        return CmdResult(1)

    st = query_status(run=run_active, extension_dirs=[ext_dir])
    assert st.ext_installed and st.ext_known and st.ext_enabled
    assert st.service_active and st.service_enabled
    assert not st.needs_relogin and not st.ext_error and st.is_on

    # Installed on disk, not yet loaded by GNOME Shell (first .deb install before relogin)
    calls = []

    def run_relogin(argv):
        calls.append(list(argv))
        if argv[:2] == ["gnome-extensions", "info"]:
            return CmdResult(1, "", "Extension ponto@local does not exist")
        if argv[:3] == ["gsettings", "get", "org.gnome.shell"] and argv[3] == "enabled-extensions":
            return CmdResult(0, "['ubuntu-dock@ubuntu.com']\n")
        if argv[:3] == ["gsettings", "get", "org.gnome.shell"] and argv[3] == "disabled-extensions":
            return CmdResult(0, "['ponto@local']\n")
        if argv[:3] == ["gsettings", "get", "org.gnome.shell"] and argv[3] == "disable-user-extensions":
            return CmdResult(0, "false\n")
        if argv[:3] == ["gsettings", "set", "org.gnome.shell"]:
            return CmdResult(0)
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return CmdResult(3, "inactive\n")
        if argv[:3] == ["systemctl", "--user", "is-enabled"]:
            return CmdResult(1, "disabled\n")
        if argv[:3] == ["systemctl", "--user", "enable"]:
            return CmdResult(0)
        return CmdResult(1)

    st2 = query_status(run=run_relogin, extension_dirs=[ext_dir])
    assert st2.needs_relogin and not st2.ext_enabled

    ok, msg = set_ponto_enabled(True, run=run_relogin, extension_dirs=[ext_dir])
    assert ok and "log out" in msg.lower()
    assert ["systemctl", "--user", "enable", "--now", "ponto.service"] in calls
    assert [
        "gsettings",
        "set",
        "org.gnome.shell",
        "enabled-extensions",
        "['ubuntu-dock@ubuntu.com', 'ponto@local']",
    ] in calls
    assert [
        "gsettings",
        "set",
        "org.gnome.shell",
        "disabled-extensions",
        "@as []",
    ] in calls


def test_control_toggle_on_and_off(tmp_path):
    from ponto.settings.control import CmdResult, set_ponto_enabled

    ext_dir = tmp_path / "ponto@local"
    ext_dir.mkdir()
    (ext_dir / "metadata.json").write_text("{}", encoding="utf-8")
    calls = []

    def fake_run(argv):
        calls.append(list(argv))
        if argv[:2] == ["gnome-extensions", "info"]:
            return CmdResult(0, "ponto@local\n  Enabled: Yes\n  State: ACTIVE\n")
        if argv[:3] == ["gsettings", "get", "org.gnome.shell"] and argv[3] == "enabled-extensions":
            return CmdResult(0, "['ponto@local']\n")
        if argv[:3] == ["gsettings", "get", "org.gnome.shell"] and argv[3] == "disable-user-extensions":
            return CmdResult(0, "false\n")
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return CmdResult(0, "active\n")
        if argv[:3] == ["systemctl", "--user", "is-enabled"]:
            return CmdResult(0, "enabled\n")
        return CmdResult(0)

    ok_off, msg_off = set_ponto_enabled(False, run=fake_run, extension_dirs=[ext_dir])
    assert ok_off and msg_off == "Ponto is off"
    assert ["gnome-extensions", "disable", "ponto@local"] in calls
    assert ["systemctl", "--user", "disable", "--now", "ponto.service"] in calls

    calls.clear()
    ok_on, msg_on = set_ponto_enabled(True, run=fake_run, extension_dirs=[ext_dir])
    assert ok_on and msg_on == "Ponto is on"
    assert ["systemctl", "--user", "enable", "--now", "ponto.service"] in calls
    assert ["gnome-extensions", "enable", "ponto@local"] in calls
