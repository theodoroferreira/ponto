# Contributing to Ponto

Contributions, bug fixes, and **platform ports** (Windows, macOS, Hyprland, KDE Plasma, Sway/Niri, and newer GNOME versions) are very welcome!

## Why porting Ponto is straightforward

Ponto is intentionally split into two decoupled layers communicating over a line-delimited JSON protocol (`src/ponto/protocol.py`):

1. **The Engine (`src/ponto`)** — audio capture, real-time transcription, multi-provider LLM routing (Gemini, Claude, ChatGPT, DeepSeek), conversation context & compaction, voice-driven auto-scroll matching, and local MediaPipe gaze estimation.
2. **The Platform Frontend** — currently implemented for GNOME Shell 50 (`extension/ponto@local`) + GTK4 settings (`src/ponto/settings`).

A new platform port does **not** need to rewrite the AI, transcription, context, or gaze engine. It only needs to provide:

| Responsibility | Current GNOME 50 / Linux implementation | Typical port equivalents |
|---|---|---|
| Capture-invisible overlay | `LatePaintEffect` on Mutter 50 (`extension/ponto@local/lib/invisible.js`) | Windows: `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` · macOS: `NSWindow.sharingType = .none` · Hyprland: C++ compositor plugin (via `hyprpm`) |
| Global hotkeys | Mutter keybindings (`extension/ponto@local/lib/keys.js`) | OS hotkey API or compositor binds (`hyprland.conf`) |
| On-demand screenshot | `Shell.Screenshot` (`extension/ponto@local/lib/screenshot.js`) | Windows DXGI/GDI · macOS ScreenCaptureKit · Wayland `grim` |
| System + mic audio capture | PipeWire `parec` (`src/ponto/audio.py`) | Windows WASAPI loopback · macOS ScreenCaptureKit/CoreAudio · Linux PipeWire (already works!) |
| Camera frames (optional eye tracking) | PipeWire `gst-launch-1.0` (`src/ponto/camera.py`) | OpenCV / AVFoundation / MediaFoundation / PipeWire |

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the complete JSON socket protocol and design details.

## Development setup (Ubuntu / GNOME 50)

### Prerequisites
- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- `gjs` and `libglib2.0-bin` (`glib-compile-schemas`) for GNOME extension tests
- GTK4 + libadwaita (`python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`) for the settings app

### Running tests

```bash
# Python engine and settings core tests
uv run pytest

# GNOME Shell extension unit tests
for f in extension/tests/*.test.js; do gjs -m "$f"; done

# Headless GNOME Shell smoke tests (optional, requires gnome-shell)
scripts/headless-smoke.sh
scripts/headless-gaze-smoke.sh
scripts/headless-follow-smoke.sh
```

### Installing locally from source

```bash
./install.sh
```

To build a `.deb` package locally:

```bash
./scripts/build-deb.sh
```

## Pull Request guidelines

1. Keep changes focused and add unit tests for new behavior (`tests/` or `extension/tests/`).
2. Run both `uv run pytest` and the `gjs -m extension/tests/*.test.js` suites before opening a PR.
3. Never commit API keys, personal data, or local configuration files.
4. For major platform ports or architectural changes, open an issue first to align on the protocol and folder structure.

## License

By contributing, you agree that your contributions will be licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)**.
