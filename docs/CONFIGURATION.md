# Configuration & Troubleshooting

All user configuration lives in `~/.config/ponto/`:

- `config.toml` — models, audio sources, context file path, and camera name (comments are preserved when edited via the Settings app).
- `keys.json` (`0600`) — API keys per provider (name, secret, active flag, and last test status). On first launch, an existing `GEMINI_API_KEY` from `~/.config/ponto/env` is imported automatically without modifying `env`.
- `assistants.json` — overrides for built-in assistants plus any custom assistants you create.
- `gaze.json` (`0600`) — 9-point eye-tracking calibration coefficients, monitor size, and date.

Most changes made in the Settings app take effect immediately without restarting the engine.

---

## Providers & Models

Select a provider in **Models & keys** (or set `answer_model` / `auto_model` directly in `config.toml`). The provider is inferred from the model name:

| Provider | Model prefixes | Default ask model | Default auto / summary model |
|---|---|---|---|
| **Gemini** | *(default)* | `gemini-3.8-flash` | `gemini-3.5-flash-lite` |
| **Claude** | `claude-` | `claude-opus-5-5` | `claude-haiku-5-5` |
| **ChatGPT** | `gpt-`, `chatgpt-`, `o1`… | `gpt-6.2-sol` | `gpt-6-luna` |
| **DeepSeek** | `deepseek-` | `deepseek-flash` | `deepseek-flash` |

- Individual assistants can override the model (and therefore provider) as long as a key is configured for that provider.
- **Live listening / transcription always uses Gemini.** Without a Gemini key, on-demand screenshot + ask still works with Claude, ChatGPT, or DeepSeek, but live listening stays unavailable.
- `deepseek-v4-pro` is text-only and does not accept screenshots.

---

## `config.toml` Reference

All keys in `~/.config/ponto/config.toml` are optional:

| Key | Default | Description |
|---|---|---|
| `assistant` | `mixed` | Default assistant ID (`mixed`, `tech-candidate`, `leetcode`, or custom ID) |
| `answer_model` | `gemini-3.8-flash` | Model for on-demand ask / screenshot |
| `auto_model` | `gemini-3.5-flash-lite` | Model for automatic replies and context summarization |
| `transcribe_model` | `gemini-3.5-transcribe-live` | Gemini live transcription model |
| `transcribe_path` | `transcribe-live` | `transcribe-live` or `live-api` |
| `default_language` | `Python` | Default programming language when applicable |
| `compact_token_limit` | `50000` | Compact older turns into a summary above this token threshold |
| `silence_ms` | `1200` | Silence pause (300–2000 ms) that ends an utterance and triggers auto-reply |
| `mic_source` | `@DEFAULT_SOURCE@` | PipeWire / PulseAudio microphone source |
| `desktop_source` | `@DEFAULT_MONITOR@` | PipeWire / PulseAudio desktop monitor source |
| `resume_path` | `~/.config/ponto/resume.md` | Background notes, briefing, talking points, or CV (Markdown/text, up to 20,000 chars) |
| `camera` | `DroidCam` | PipeWire video node name for optional eye tracking |

After editing `config.toml` manually, restart the engine:

```bash
systemctl --user restart ponto.service
```

### Background Context (`resume.md`)

Place meeting notes, presentation talking points, interview prep, or a CV in `~/.config/ponto/resume.md` (plain text or Markdown, up to 20,000 characters). Every assistant includes it as grounding context without inventing facts outside the document.

To extract from PDF:

```bash
pdftotext -layout briefing.pdf ~/.config/ponto/resume.md
systemctl --user restart ponto.service
```

---

## GNOME Extension GSettings (`org.gnome.shell.extensions.ponto`)

Schema directory:
- `.deb` install: `/usr/share/gnome-shell/extensions/ponto@local/schemas`
- Source install: `~/.local/share/gnome-shell/extensions/ponto@local/schemas`

Example CLI change:

```bash
S=/usr/share/gnome-shell/extensions/ponto@local/schemas
gsettings --schemadir "$S" set org.gnome.shell.extensions.ponto theme "'dark'"
gsettings --schemadir "$S" set org.gnome.shell.extensions.ponto toggle-listen "['<Control><Super>j']"
```

| Key | Default | Description |
|---|---|---|
| `language` | `'auto'` | Interface language: `'auto'` follows the system, or a code from `src/ponto/locales` such as `'en'` or `'pt_BR'` |
| `theme` | `'auto'` | `'auto'`, `'dark'`, or `'light'` (synced with Settings app) |
| `dock-order` | `['grip','assistant','status','gaze','capture','ask','listen','gear']` | Order of controls on the dock |
| `dock-hidden` | `[]` | Hidden dock item IDs |
| `dock-height` | `'standard'` | `'compact'` (36 px), `'standard'` (44 px), or `'large'` (52 px) |
| `dock-min-width` | `360` | Minimum dock width (300–480 px) |
| `dock-opacity` | `66` | Dock glass opacity (30–95%) |
| `dock-full-hints` | `false` | Show full shortcut hints on dock buttons |
| `scroll-pointer` | `true` | Allow mouse wheel / touchpad scrolling on the answer card |
| `follow-speech` | `true` | Voice-driven auto-scroll while reading aloud |
| `reading-line` | `33` | Target reading line height (10–60% of the card text area) |
| `follow-smoothness` | `'normal'` | Voice-scroll responsiveness: `'smooth'`, `'normal'`, or `'fast'` |
| `follow-pause` | `true` | Manual scroll pauses voice-scrolling until the next answer |
| `card-more` | `true` | Show the "more below" button when text overflows |
| `card-fade` | `true` | Fade the bottom edge of overflowing text |
| `card-width` | `'assistant'` | `'narrow'` (360 px), `'wide'` (720 px), or `'assistant'` |
| `card-font` | `15` | Base font size on wide cards (12–22 px; +2 px on narrow cards) |
| `card-opacity` | `82` | Card glass opacity (40–100%) |
| `gaze-margin` | `60` | Dead-zone margin around the dock before moving (0–200 px) |
| `gaze-dwell` | `0.5` | Dwell time outside the margin before moving (0–2 s) |
| `gaze-glide` | `'normal'` | Dock movement style: `'soft'`, `'normal'`, or `'jump'` |
| `gaze-point-time` | `2.0` | Seconds per calibration point (1–4 s) |
| `gaze-autostart` | `false` | Enable gaze tracking on engine connect (never auto-opens calibration) |
| `gaze-stop-on-move` | `true` | Disable gaze tracking when you drag or nudge the dock manually |
| `gaze-pause-hidden` | `true` | Pause camera capture while the panel is hidden |
| `gaze-warnings` | `true` | Show camera status pills below the dock |

---

## Eye Tracking & Camera Setup

Eye tracking reads your camera through **PipeWire** so browsers and video-call apps can share the same video feed simultaneously.

1. Enable PipeWire camera access in your browser:
   - **Firefox**: `about:config` → `media.webrtc.camera.allow-pipewire` = `true`, then restart.
   - **Chrome / Chromium**: `chrome://flags/#enable-webrtc-pipewire-camera` → **Enabled**, then restart.
2. If using **DroidCam**, connect it *before* opening your browser.
3. Toggle eye tracking with `Ctrl+Super+G` or the target button on the dock. On first use, a 9-point calibration runs automatically (~18 s). You can recalibrate anytime from `✦` → **Calibrate gaze**.

### Common Dock Warnings

Shown here in English; the dock uses your interface language.

| Warning | Fix |
|---|---|
| `no face on camera` | Face is obscured or lighting is too low; tracking resumes automatically when detected. |
| `camera not found in PipeWire` | Camera is disconnected, wrong name in `camera`, or another app opened `/dev/video0` directly (bypassing PipeWire). |
| `camera has no formats: restart wireplumber before the call` | Virtual camera connected after PipeWire started. Run `systemctl --user restart wireplumber` **outside a call** (briefly resets audio/video streams). |
| `camera stopped sending video` | Camera disconnected; the engine reconnects automatically. |
| `eye tracking: calibrate first` | Calibration missing or saved for a different monitor resolution. |

---

## Diagnostics

```bash
systemctl --user status ponto.service
journalctl --user -u ponto.service -f         # engine logs
journalctl --user -b -g ponto@local           # GNOME Shell extension logs
```
