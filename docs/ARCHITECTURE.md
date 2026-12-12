# Ponto Architecture

Ponto consists of three cooperating components connected through a local Unix domain socket (`$XDG_RUNTIME_DIR/ponto.sock`, mode `0600`):

```
┌──────────────────────────────┐        Unix Socket (0600)        ┌──────────────────────────────┐
│   Platform Overlay / Dock    │ ◄─────── JSON-lines ───────────► │     Python Engine (ponto)    │
│   (GNOME Shell 50 extension) │                                  │  - PipeWire audio capture    │
│   - Capture-invisible layer  │                                  │  - Gemini live transcription │
│   - Global hotkeys           │                                  │  - Multi-provider LLM router │
│   - On-demand screenshot     │                                  │  - Conversation context      │
│   - Voice-driven auto-scroll │                                  │  - MediaPipe gaze tracker    │
└──────────────────────────────┘                                  └──────────────▲───────────────┘
                                                                                 │
                                                                  ┌──────────────┴───────────────┐
                                                                  │   Settings App (GTK4 / Adw)  │
                                                                  │   - API keys & models        │
                                                                  │   - Custom assistants        │
                                                                  │   - Dock, reading & gaze UI  │
                                                                  │   - On/Off service control   │
                                                                  └──────────────────────────────┘
```

## 1. Python Engine (`src/ponto`)

Runs as a `systemd --user` service (`ponto.service`) or via `python -m ponto`.

- **`server.py` / `protocol.py`**: Line-delimited JSON server over `$XDG_RUNTIME_DIR/ponto.sock` (`0600`). Supports two client roles via `{"type": "hello", "role": "panel" | "settings"}`. When no `panel` client is connected, the engine automatically pauses camera tracking.
- **`audio.py` / `transcribe.py`**: Captures microphone (`@DEFAULT_SOURCE@`) and desktop audio monitor (`@DEFAULT_MONITOR@`) via `parec` (PipeWire/PulseAudio) as 16 kHz s16le mono PCM and streams both channels to Gemini transcription with echo filtering and pause-based utterance segmentation (`silence_ms`).
- **`llm.py` / `providers.py` / `answer.py`**: Streams responses from Gemini, Claude, ChatGPT, or DeepSeek. Provider selection is inferred directly from the chosen model name. Supports customizable system prompts (`assistants.json`) and optional background briefing/notes (`resume.md`).
- **`context.py`**: Keeps rolling conversation context in memory and compacts older turns into a summary once the token budget (`compact_token_limit`) is exceeded. Nothing is written to disk.
- **`camera.py` / `face.py` / `gaze.py` / `tracker.py`**: Optional local eye tracking. Reads frames from a PipeWire video node via `gst-launch-1.0` (so video call apps can share the same camera), extracts 20 face/iris features locally via MediaPipe (`face_landmarker.task`), and maps them to screen coordinates using a 9-point ridge-regression calibration (`gaze.json`).

## 2. GNOME Shell 50 Extension (`extension/ponto@local`)

Runs inside the GNOME Shell Wayland compositor process (`Mutter 50`).

- **Capture invisibility (`lib/invisible.js`)**: Wraps `global.stage` with a custom `Clutter.Effect` (`LatePaintEffect`). During normal stage traversal, `HiddenPanel` skips painting. `LatePaintEffect` lets the stage finish painting (including any `AFTER_ACTOR_PAINT` screencast/screenshot blit) and then paints `HiddenPanel` directly into the active monitor view framebuffer right before buffer swap. Offscreen captures (`Shell.Screenshot`, PipeWire screencasts, OBS, browser screen sharing) never receive the panel unless the user toggles the red "capturable" eye icon on the dock.
- **UI & reading (`lib/panel.js`, `lib/follow.js`, `lib/theme.js`, `lib/markdown.js`)**: Floating dock and expandable response card with adaptive width, Markdown-to-Pango rendering, and voice-following auto-scroll (`follow.js`) that matches live spoken words against the rendered answer.
- **Screenshots (`lib/screenshot.js`)**: Captures the primary monitor into `$XDG_RUNTIME_DIR/ponto/shot-*.png` (`0700` dir, `PRIVATE` file). Because `Shell.Screenshot` renders offscreen, the panel is never included even when visible on screen. The engine validates the path is inside `$XDG_RUNTIME_DIR/ponto`, reads it into memory, and deletes the file immediately.

## 3. Settings Application (`src/ponto/settings`)

A standalone GTK4 + libadwaita app running on the system Python (`/usr/bin/python3`) using only stdlib + `PyGObject` + pure-stdlib modules from `ponto`.

- Edits `~/.config/ponto/config.toml` (preserving comments), `~/.config/ponto/keys.json` (`0600`), and `~/.config/ponto/assistants.json`.
- Edits GNOME extension GSettings live (`org.gnome.shell.extensions.ponto`).
- Notifies the engine to hot-reload via `{"type": "reload"}` on the Unix socket.
- Controls extension + `systemd --user` service state (`control.py`) with a single On/Off switch.

## 4. Socket Protocol Summary (`src/ponto/protocol.py`)

All messages are single-line UTF-8 JSON objects terminated by `\n`.

### Client → Engine
- `{"type": "hello", "role": "panel" | "settings"}`
- `{"type": "ask", "screenshot_path": "/run/user/.../ponto/shot-....png" | null}`
- `{"type": "listen", "on": true | false}`
- `{"type": "mic", "on": true | false}`
- `{"type": "cancel"}`
- `{"type": "reset"}`
- `{"type": "assistant", "assistant": "<id>"}`
- `{"type": "gaze", "on": true | false, "width": 1920, "height": 1080}`
- `{"type": "calibrate", "action": "start" | "point" | "cancel" | "clear", ...}`
- `{"type": "reload"}`
- `{"type": "ui", "action": "gaze-toggle" | "calibrate"}`

### Engine → Client
- `{"type": "state", "listening": bool, "mic": bool, "busy": bool, "error": str | null, "error_code": str | null, "error_params": object | null, "assistant": str, "assistants": [...], "panel": bool, "gaze": str, "gaze_detail": str | null, "gaze_detail_code": str | null, "gaze_detail_params": object | null}`
- `{"type": "answer_start", "id": int, "kind": "ask" | "auto"}`
- `{"type": "answer_delta", "id": int, "text": str}`
- `{"type": "answer_end", "id": int}`
- `{"type": "speech", "text": "..."}`
- `{"type": "gaze_point", "x": float, "y": float}`
- `{"type": "calibration", ...}`
- `{"type": "ui", "action": "gaze-toggle" | "calibrate"}`

### Texts in messages

The engine doesn't know the interface language. `error` and `gaze_detail` (and `reason`, in a failed `calibration`) carry readable English text. When the text is in the catalogs, `<field>_code` holds its key and `<field>_params` its variables, so the client can show it translated; otherwise both are `null`. Each item in `assistants` has a `desc_code` for the same purpose, `null` once the user edits the description. A client that ignores these fields still works, in English.

## 5. Interface Languages

Each language is one flat JSON file in `src/ponto/locales`; `en.json` is the reference. The Settings app reads them through `src/ponto/i18n.py`, and the extension through `lib/i18n.js` and `lib/locales.js`, from a `locales` folder that the installers copy into the extension directory.

The `language` GSettings key picks the language (`auto` follows the system) and both apps switch without restarting. A language is matched by exact code, then by base language, then by another region of the same language, then English. A text missing from a language also falls back to English.

## 6. Privacy & Security Invariants

- **No telemetry**: Ponto only connects to the LLM/transcription API endpoints you configure with your own API keys.
- **No disk persistence of conversations**: Audio buffers, transcripts, answers, screenshots, and camera frames stay strictly in memory (temporary screenshot PNGs are unlinked immediately upon read).
- **Local-only computer vision**: Eye tracking runs locally on CPU with MediaPipe; camera frames never leave the machine.
- **Strict permissions**: Config dir (`0700`), `keys.json` (`0600`), `gaze.json` (`0600`), Unix socket (`0600`), and screenshot dir (`0700`).
