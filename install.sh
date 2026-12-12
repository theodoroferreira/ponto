#!/bin/bash
# Install Ponto for the current user (GNOME Shell 50, Wayland). Safe to re-run.
set -euo pipefail

UUID=ponto@local
REPO=$(cd "$(dirname "$0")" && pwd)
EXT_DIR=~/.local/share/gnome-shell/extensions/$UUID
CONF_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/ponto
UNIT_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
APPS_DIR=${XDG_DATA_HOME:-$HOME/.local/share}/applications
ICON_DIR=${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps

command -v uv >/dev/null || { echo "uv não encontrado: https://docs.astral.sh/uv/"; exit 1; }
command -v parec >/dev/null || { echo "parec não encontrado (pacote pulseaudio-utils)"; exit 1; }
command -v gst-launch-1.0 >/dev/null || { echo "gst-launch-1.0 não encontrado (pacotes gstreamer1.0-tools e gstreamer1.0-pipewire)"; exit 1; }
command -v pw-dump >/dev/null || { echo "pw-dump não encontrado (pacote pipewire-bin)"; exit 1; }
/usr/bin/python3 -c "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1'); from gi.repository import Gtk, Adw" 2>/dev/null || {
    echo "GTK4/libadwaita para Python não encontrado (pacotes python3-gi, gir1.2-gtk-4.0 e gir1.2-adw-1)"
    exit 1
}

echo "==> ambiente Python"
(cd "$REPO" && uv sync --quiet)

echo "==> modelo do rosto (seguir o olhar)"
MODEL=$(cd "$REPO" && uv run --quiet python -c 'from ponto.face import model_path; print(model_path())')
MODEL_URL=$(cd "$REPO" && uv run --quiet python -c 'from ponto.face import MODEL_URL; print(MODEL_URL)')
MODEL_SHA256=$(cd "$REPO" && uv run --quiet python -c 'from ponto.face import MODEL_SHA256; print(MODEL_SHA256)')
if [ ! -f "$MODEL" ]; then
    mkdir -p "$(dirname "$MODEL")"
    if curl -fsSL -o "$MODEL.part" "$MODEL_URL"; then
        if echo "$MODEL_SHA256  $MODEL.part" | sha256sum -c --status -; then
            mv "$MODEL.part" "$MODEL"
        else
            rm -f "$MODEL.part"
            echo "    aviso: checksum SHA-256 inválido no modelo; arquivo descartado"
        fi
    else
        rm -f "$MODEL.part"
        echo "    aviso: não consegui baixar o modelo; seguir o olhar fica indisponível"
    fi
fi

echo "==> extensão $UUID"
rm -rf "$EXT_DIR"
mkdir -p "$EXT_DIR"
cp -r "$REPO/extension/$UUID/." "$EXT_DIR/"
glib-compile-schemas "$EXT_DIR/schemas"

echo "==> app de configurações (local.ponto.Settings)"
mkdir -p "$APPS_DIR" "$ICON_DIR"
sed "s|@REPO@|$REPO|g" "$REPO/assets/local.ponto.Settings.desktop.in" > "$APPS_DIR/local.ponto.Settings.desktop"
cp "$REPO/assets/local.ponto.Settings.svg" "$ICON_DIR/local.ponto.Settings.svg"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS_DIR" 2>/dev/null || true

if [ -d ~/.local/share/gnome-shell/extensions/overlay-spike@local ]; then
    echo "==> removendo protótipo overlay-spike@local"
    gnome-extensions disable overlay-spike@local 2>/dev/null || true
    rm -rf ~/.local/share/gnome-shell/extensions/overlay-spike@local
fi

echo "==> configuração em $CONF_DIR"
mkdir -p "$CONF_DIR"
chmod 700 "$CONF_DIR"
if [ ! -f "$CONF_DIR/config.toml" ]; then
    cat > "$CONF_DIR/config.toml" <<'TOML'
# Ponto — descomente para mudar os padrões.
# answer_model = "gemini-3.8-flash"        # print + perguntar (ou claude-…, gpt-…, deepseek-…)
# auto_model = "gemini-3.5-flash-lite"     # respostas automáticas e resumo
# transcribe_model = "gemini-3.5-transcribe-live"
# transcribe_path = "transcribe-live"      # ou "live-api"
# default_language = "Python"              # quando o editor não aparece no print
# compact_token_limit = 50000
# silence_ms = 1200                        # 300–2000
# mic_source = "@DEFAULT_SOURCE@"
# desktop_source = "@DEFAULT_MONITOR@"
# resume_path = "~/.config/ponto/resume.md" # seu contexto, pauta ou CV (Markdown ou texto)
# camera = "DroidCam"                      # nome da câmera no PipeWire (seguir o olhar)
TOML
fi

echo "==> serviço systemd --user"
mkdir -p "$UNIT_DIR"
sed "s|@REPO@|$REPO|g" "$REPO/systemd/ponto.service.in" > "$UNIT_DIR/ponto.service"
systemctl --user daemon-reload
systemctl --user enable ponto.service >/dev/null 2>&1
systemctl --user restart ponto.service
echo "    motor: $(systemctl --user is-active ponto.service || true)"

echo
echo "Pronto. Faça logout/login e rode: gnome-extensions enable $UUID"
echo "Para configurar chaves e ajustes, abra o app Ponto no menu de aplicativos ou clique na engrenagem da dock."
