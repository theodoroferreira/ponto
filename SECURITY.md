# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in Ponto (such as secret leakage, local privilege escalation, command injection, or unintended screen capture exposure), please report it privately using [**GitHub Private Vulnerability Reporting**](https://github.com/theodoroferreira/ponto/security/advisories/new) instead of opening a public issue.

Please include:
- A clear description of the issue and potential impact
- Steps to reproduce or a minimal proof of concept
- Affected OS / GNOME Shell version and Ponto commit or release

## Security Model & Scope

- **Local trust boundary**: Ponto runs as a user-level daemon (`ponto.service`) and GNOME Shell extension (`ponto@local`) communicating over `$XDG_RUNTIME_DIR/ponto.sock` (`0600`).
- **API keys**: Stored locally in `~/.config/ponto/keys.json` (`0600`), sent only in HTTP authentication headers (never URL query strings), and scrubbed from UI/error messages.
- **Temporary screenshots**: Written to `$XDG_RUNTIME_DIR/ponto` (`0700`), validated by the engine to be inside that directory, read into memory, and deleted immediately.
- **Data sent to third parties**: When you use live listening or ask features, audio is streamed to Google Gemini for transcription and text/screenshots/notes (`resume.md`) are sent to the AI provider you configured. Camera frames for eye tracking are processed locally and never leave your machine.
- **Capture invisibility**: Relies on Mutter 50 internals (`LatePaintEffect`) and is best-effort for GNOME Shell 50 on Wayland. Future compositor updates can change capture behavior; always verify before sensitive screen shares.
