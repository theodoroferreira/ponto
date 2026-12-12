# Ponto

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![CI](https://github.com/theodoroferreira/ponto/actions/workflows/ci.yml/badge.svg)](https://github.com/theodoroferreira/ponto/actions/workflows/ci.yml)
[![Platform: Ubuntu GNOME 50](https://img.shields.io/badge/Linux-Ubuntu%20%2F%20GNOME%2050%20Wayland-orange)](docs/ARCHITECTURE.md)

**A real-time, capture-invisible AI teleprompter and assistant for interviews, meetings, and presentations.**

Ponto listens to your conversation, captures screen context on demand, and renders streaming responses on a floating glass panel at the top of your primary monitor. On **GNOME Shell 50 (Wayland)**, **the overlay is designed not to appear in screenshots, screen recordings, OBS, or browser screen sharing** (unless you explicitly toggle the visibility eye icon for demos).

> **Languages:** The interface (dock and Settings app) is available in **English** and **Brazilian Portuguese**. It follows your system language; change it under **General → Interface language**. Responses follow the language spoken or shown on screen, whatever the interface language. To add yours, translate one JSON file — see [Adding a language](CONTRIBUTING.md#adding-a-language).
>
> **Looking for Windows, macOS, or Hyprland/KDE support?**
> The core Python engine (audio, transcription, multi-provider LLMs, voice scrolling, and local eye tracking) communicates over a simple JSON socket protocol. **Platform ports are very welcome** — see [Platform Support](#platform-support--porting) and [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Screenshots

| What's on your screen | What a screenshot or screen recording captures |
|---|---|
| ![LeetCode problem in a browser with the Ponto dock and an answer card floating at the top right of the screen](docs/images/overlay-on-screen.png) | ![The same browser window in a screenshot, without the Ponto dock or card](docs/images/overlay-in-capture.png) |

<details>
<summary><b>Settings app</b></summary>

| Models & keys | Assistants |
|---|---|
| ![Models & keys page with the four AI providers, the Gemini key list, and the answer models](docs/images/settings-models.png) | ![Assistants page with the list of assistants and the prompt editor](docs/images/settings-assistants.png) |

| Dock | Reading |
|---|---|
| ![Dock page with a live preview and a switch for each button](docs/images/settings-dock.png) | ![Reading page with the reading line preview and voice-driven scrolling options](docs/images/settings-reading.png) |

| Eye tracking (beta) | General |
|---|---|
| ![Eye tracking page with the gaze preview, camera, and calibration options](docs/images/settings-gaze.png) | ![General page with theme, interface language, and audio options](docs/images/settings-general.png) |

</details>

---

## Features

- **Capture-invisible overlay (GNOME 50 / Wayland)**: Renders directly into the compositor's output framebuffer after screen-capture blits (`Mutter 50`), designed to stay absent from screenshots and screen shares.
- **Multi-provider AI**: Use **Gemini**, **Claude**, **ChatGPT**, or **DeepSeek** with your own API keys (live audio transcription uses Gemini).
- **Voice-driven auto-scrolling**: Tracks what you read aloud and smoothly scrolls the teleprompter card to keep your reading line steady; auto-advances queued responses once you finish reading.
- **Local eye tracking (optional)**: Follows your gaze across the screen using MediaPipe locally on CPU so the teleprompter stays near where you are looking (shares your webcam via PipeWire with video calls).
- **Customizable assistants & context**: Switch between built-in or custom system prompts on the fly and attach background notes, talking points, or a briefing (`resume.md`).
- **Native GTK4 Settings app**: Configure API keys, models, custom prompts, dock layout, reading behavior, eye tracking, audio devices, theme (light, dark, or automatic), and interface language, and toggle Ponto on/off without touching the terminal.

---

## Platform Support & Porting

| Platform | Status | Notes |
|---|---|---|
| **Ubuntu / GNOME Shell 50 (Wayland)** | Supported | Ready-made `.deb` ([Releases](https://github.com/theodoroferreira/ponto/releases/latest)) & source installer (`./install.sh`) |
| **Linux — Hyprland / Omarchy / Arch** | Help wanted | Engine works as-is; needs Wayland overlay + compositor plugin |
| **Linux — KDE Plasma / other Wayland** | Help wanted | Engine works as-is; needs compositor-specific invisible overlay |
| **Windows** | Help wanted | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` + WASAPI loopback |
| **macOS** | Help wanted | `NSWindow.sharingType = .none` + ScreenCaptureKit audio |

Interested in building a port? Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Quick Start (Ubuntu / GNOME 50)

### Prerequisites

- Ubuntu with **GNOME Shell 50** on **Wayland** (other GNOME versions are not supported because the invisibility layer hooks Mutter 50 internals).
- **Headphones** when live listening is enabled, so your microphone does not pick up the other participant's audio.

### Option 1: Install the `.deb` (recommended)

For 64-bit Intel/AMD machines (`amd64`) with Python 3.14. Already installed Ponto with `./install.sh`? Run `./uninstall.sh` first, because that copy of the extension takes priority over the packaged one.

1. Download `ponto_<version>_amd64.deb` and `SHA256SUMS.txt` from the [latest release](https://github.com/theodoroferreira/ponto/releases/latest).
2. In the download folder, check the file and install it, replacing `<version>` with the one you downloaded:

   ```bash
   sha256sum -c SHA256SUMS.txt
   sudo apt install ./ponto_<version>_amd64.deb
   ```

3. Continue with [First run](#first-run).

To update, install the newer `.deb` the same way, run `systemctl --user daemon-reload && systemctl --user restart ponto.service`, then log out and back in. Your keys and settings are kept.

To remove (keeps `~/.config/ponto`): `sudo apt remove ponto`.

### Option 2: Install from source

You also need [`uv`](https://docs.astral.sh/uv/) and these system packages:

```bash
sudo apt install pulseaudio-utils pipewire-bin gstreamer1.0-tools gstreamer1.0-pipewire \
  python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 libglib2.0-bin
```

```bash
git clone https://github.com/theodoroferreira/ponto.git
cd ponto
./install.sh
```

Then continue with [First run](#first-run). To uninstall (keeps `~/.config/ponto`): `./uninstall.sh`.

To build the `.deb` yourself instead, run `./scripts/build-deb.sh`. The package is written to `dist/`.

### First run

1. Log out and log back in once so GNOME Shell loads the new extension.
2. Open **Ponto** from your application menu.
3. Add your API key under **Models & keys** (Gemini is required for live listening; Claude, ChatGPT, and DeepSeek work for answers).
4. Turn on the **Ponto** switch in the bottom-left sidebar card. Use it anytime to turn the panel and engine on or off.

---

## Keyboard Shortcuts

| Action | Default Shortcut |
|---|---|
| Screenshot + ask | `Ctrl+Super+Enter` |
| Ask without new screenshot | `Ctrl+Super+Shift+Enter` |
| Toggle live listening | `Ctrl+Super+L` |
| Mute / unmute microphone | `Ctrl+Super+Shift+L` |
| Hide / show panel | `Ctrl+Super+B` |
| Scroll answer | `Ctrl+Super+Up` / `Down` (or mouse wheel / touchpad) |
| Previous / next answer | `Ctrl+Super+Left` / `Right` |
| Card opacity + / − | `Ctrl+Super+=` / `−` |
| Move / compress panel | `Ctrl+Super+Shift+Arrows` (or drag the `⠿` handle) |
| Cancel streaming answer | `Ctrl+Super+Backspace` |
| New session (clear context) | `Ctrl+Super+Shift+N` |
| Cycle assistant | `Ctrl+Super+A` (or click `✦` on the dock) |
| Toggle eye tracking | `Ctrl+Super+G` (or click the target icon) |
| Toggle capture visibility (for demos) | Click the eye icon on the dock |

> **Privacy reminder:** Unlike the floating overlay, the **Settings window** is a regular GTK4 window and **will** appear in screenshots and screen shares. Close it before sharing your screen (the dock and engine keep running).

---

## Privacy & Security

- **What leaves your machine**: while listening is on, microphone and desktop audio is streamed to Google Gemini for transcription. Transcripts, screenshots you request, and `resume.md` are sent to the AI provider you selected. Their retention and training policies apply. Camera frames never leave your machine.
- **No local conversation logs**: audio buffers, transcripts, LLM responses, and temporary screenshots are kept in memory (temporary PNGs are deleted immediately after reading).
- **Local-only computer vision**: eye tracking runs locally on CPU with MediaPipe (`face_landmarker.task`, SHA-256 verified on download).
- **Strict file permissions**: API keys (`~/.config/ponto/keys.json`), gaze calibration (`gaze.json`), and the Unix socket (`$XDG_RUNTIME_DIR/ponto.sock`) use mode `0600`.
- See [SECURITY.md](SECURITY.md) for reporting vulnerabilities.

---

## Responsible Use

Ponto transcribes other people's voices. Get their consent where the law requires it, and follow the rules of your interview, exam, employer, or meeting platform.

---

## Documentation

- [**docs/CONFIGURATION.md**](docs/CONFIGURATION.md) — full `config.toml` & GSettings key reference, multi-provider defaults, background briefing (`resume.md`), eye tracking calibration, and camera/PipeWire troubleshooting.
- [**docs/ARCHITECTURE.md**](docs/ARCHITECTURE.md) — system architecture, Unix socket JSON protocol, and how Mutter 50 capture invisibility works.
- [**CONTRIBUTING.md**](CONTRIBUTING.md) — development setup, test suites, `.deb` packaging, and porting guide.

---

## License & Credits

- Licensed under the **GNU General Public License v3.0 or later** — see [LICENSE](LICENSE).
- Provider brand icons in `src/ponto/settings/logos/` are sourced from [LobeHub Icons](https://github.com/lobehub/lobe-icons) under the MIT License (see [src/ponto/settings/logos/LICENSE](src/ponto/settings/logos/LICENSE)).
