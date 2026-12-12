#!/bin/bash
# Remove Ponto's service, extension, and desktop entry. Keeps ~/.config/ponto.
set -euo pipefail
UUID=ponto@local
UNIT=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/ponto.service
APPS_DIR=${XDG_DATA_HOME:-$HOME/.local/share}/applications
ICON_DIR=${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps

systemctl --user disable --now ponto.service 2>/dev/null || true
rm -f "$UNIT"
systemctl --user daemon-reload
gnome-extensions disable $UUID 2>/dev/null || true
rm -rf ~/.local/share/gnome-shell/extensions/$UUID
rm -f "$APPS_DIR/local.ponto.Settings.desktop"
rm -f "$ICON_DIR/local.ponto.Settings.svg"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS_DIR" 2>/dev/null || true
rm -f "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/ponto.sock"
echo "Removido. Configuração mantida em ${XDG_CONFIG_HOME:-$HOME/.config}/ponto"
