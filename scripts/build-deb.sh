#!/bin/bash
# Build a distributable Ubuntu .deb package for Ponto (GNOME Shell 50, Wayland).
# Usage: ./scripts/build-deb.sh [--version 0.1.0] [--output dist] [--no-face-model]
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
OUT_DIR="$REPO/dist"
VERSION=""
INCLUDE_FACE_MODEL=1
UUID="ponto@local"

usage() {
    cat <<'EOF'
Usage: ./scripts/build-deb.sh [options]

Options:
  --version <ver>   Version of the .deb package (default: read from pyproject.toml)
  --output <dir>    Output directory for the .deb (default: ./dist)
  --no-face-model   Don't bundle face_landmarker.task (3.6 MB) in the package
  -h, --help        Show this help
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --version)
            VERSION="${2:?--version needs a value}"
            shift 2
            ;;
        --output)
            OUT_DIR="${2:?--output needs a value}"
            shift 2
            ;;
        --no-face-model)
            INCLUDE_FACE_MODEL=0
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
done

for cmd in dpkg-deb dpkg uv glib-compile-schemas /usr/bin/python3; do
    command -v "$cmd" >/dev/null || { echo "Required tool not found: $cmd" >&2; exit 1; }
done

if [ -z "$VERSION" ]; then
    VERSION=$(/usr/bin/python3 -c "import tomllib, pathlib; print(tomllib.loads(pathlib.Path('$REPO/pyproject.toml').read_text())['project']['version'])")
fi

ARCH=$(dpkg --print-architecture)
PY_REAL=$(readlink -f /usr/bin/python3)
PY_MAJMIN=$(/usr/bin/python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PY_NEXT_MINOR=$(/usr/bin/python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor + 1}")')

WORK=$(mktemp -d "${TMPDIR:-/tmp}/ponto-deb.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

STAGE="$WORK/pkg"
mkdir -p \
    "$STAGE/DEBIAN" \
    "$STAGE/opt/ponto/app" \
    "$STAGE/usr/bin" \
    "$STAGE/usr/lib/systemd/user" \
    "$STAGE/usr/share/applications" \
    "$STAGE/usr/share/icons/hicolor/scalable/apps" \
    "$STAGE/usr/share/gnome-shell/extensions/$UUID" \
    "$STAGE/usr/share/doc/ponto" \
    "$STAGE/usr/share/ponto"

echo "==> Packaging Ponto $VERSION ($ARCH, Python $PY_MAJMIN)"

echo "==> Copying Python code"
cp -a "$REPO/src/ponto" "$STAGE/opt/ponto/app/ponto"
find "$STAGE/opt/ponto/app" -type d -name "__pycache__" -exec rm -rf {} +
find "$STAGE/opt/ponto/app" -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete

echo "==> Building the production Python environment (/opt/ponto/venv)"
(cd "$REPO" && uv export --frozen --no-dev --no-emit-project --no-hashes --quiet -o "$WORK/requirements.txt")
uv venv --quiet --python "$PY_REAL" "$STAGE/opt/ponto/venv"
uv pip install --quiet --python "$STAGE/opt/ponto/venv/bin/python" --no-compile -r "$WORK/requirements.txt"

SITE_PKGS="$STAGE/opt/ponto/venv/lib/python${PY_MAJMIN}/site-packages"
printf '/opt/ponto/app\n' > "$SITE_PKGS/ponto.pth"

# Keep only clean Python symlinks in venv/bin (no build-path shebangs or activate scripts).
find "$STAGE/opt/ponto/venv/bin" -mindepth 1 -maxdepth 1 -delete
ln -s "$PY_REAL" "$STAGE/opt/ponto/venv/bin/python"
ln -s "$PY_REAL" "$STAGE/opt/ponto/venv/bin/python3"
ln -s "$PY_REAL" "$STAGE/opt/ponto/venv/bin/python${PY_MAJMIN}"

# Drop any cached bytecode from build staging and compile with final /opt/ponto paths.
find "$STAGE/opt/ponto" -type d -name "__pycache__" -exec rm -rf {} +
find "$STAGE/opt/ponto" -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete
/usr/bin/python3 -m compileall -q -f -s "$STAGE" -p / "$STAGE/opt/ponto/app"
/usr/bin/python3 -W ignore::SyntaxWarning -m compileall -q -f -s "$STAGE" -p / \
    -x '/tests?/' "$STAGE/opt/ponto/venv" || true

echo "==> Installing executables (/usr/bin/ponto and /usr/bin/ponto-settings)"
cat > "$STAGE/usr/bin/ponto" <<'SH'
#!/bin/sh
exec /opt/ponto/venv/bin/python3 -m ponto "$@"
SH
chmod 0755 "$STAGE/usr/bin/ponto"

cat > "$STAGE/usr/bin/ponto-settings" <<'SH'
#!/bin/sh
exec env PYTHONPATH="/opt/ponto/app${PYTHONPATH:+:$PYTHONPATH}" /usr/bin/python3 -m ponto.settings "$@"
SH
chmod 0755 "$STAGE/usr/bin/ponto-settings"

if [ "$INCLUDE_FACE_MODEL" -eq 1 ]; then
    echo "==> Including the face model (eye tracking)"
    USER_MODEL=$(PYTHONPATH="$REPO/src" /usr/bin/python3 -c 'from ponto.face import model_path; print(model_path())')
    MODEL_URL=$(PYTHONPATH="$REPO/src" /usr/bin/python3 -c 'from ponto.face import MODEL_URL; print(MODEL_URL)')
    MODEL_SHA256=$(PYTHONPATH="$REPO/src" /usr/bin/python3 -c 'from ponto.face import MODEL_SHA256; print(MODEL_SHA256)')
    TARGET_MODEL="$STAGE/usr/share/ponto/face_landmarker.task"
    if [ -f "$USER_MODEL" ]; then
        cp "$USER_MODEL" "$TARGET_MODEL"
    else
        curl -fsSL -o "$TARGET_MODEL" "$MODEL_URL"
    fi
    if ! echo "$MODEL_SHA256  $TARGET_MODEL" | sha256sum -c --status -; then
        echo "Error: the SHA-256 checksum of face_landmarker.task doesn't match!" >&2
        exit 1
    fi
    chmod 0644 "$TARGET_MODEL"
else
    rmdir "$STAGE/usr/share/ponto"
fi

echo "==> Including licenses (/usr/share/doc/ponto/copyright)"
cp "$REPO/LICENSE" "$STAGE/usr/share/doc/ponto/LICENSE"
cat > "$STAGE/usr/share/doc/ponto/copyright" <<'COPY'
Ponto — https://github.com/theodoroferreira/ponto
License: GPL-3.0-or-later (full text in /usr/share/doc/ponto/LICENSE)

Provider brand icons (src/ponto/settings/logos/):
Copyright (c) 2023 LobeHub — MIT License
(full text in /opt/ponto/app/ponto/settings/logos/LICENSE)
COPY
chmod 0644 "$STAGE/usr/share/doc/ponto/LICENSE" "$STAGE/usr/share/doc/ponto/copyright"

echo "==> Installing the GNOME Shell extension ($UUID)"
cp -a "$REPO/extension/$UUID/." "$STAGE/usr/share/gnome-shell/extensions/$UUID/"
cp -a "$REPO/src/ponto/locales" "$STAGE/usr/share/gnome-shell/extensions/$UUID/locales"
glib-compile-schemas "$STAGE/usr/share/gnome-shell/extensions/$UUID/schemas"

echo "==> Installing the systemd --user service, icon and menu entry"
sed 's|^ExecStart=.*|ExecStart=/usr/bin/ponto|' \
    "$REPO/systemd/ponto.service.in" > "$STAGE/usr/lib/systemd/user/ponto.service"
chmod 0644 "$STAGE/usr/lib/systemd/user/ponto.service"

sed 's|^Exec=.*|Exec=/usr/bin/ponto-settings|' \
    "$REPO/assets/local.ponto.Settings.desktop.in" > "$STAGE/usr/share/applications/local.ponto.Settings.desktop"
chmod 0644 "$STAGE/usr/share/applications/local.ponto.Settings.desktop"

cp "$REPO/assets/local.ponto.Settings.svg" \
    "$STAGE/usr/share/icons/hicolor/scalable/apps/local.ponto.Settings.svg"
chmod 0644 "$STAGE/usr/share/icons/hicolor/scalable/apps/local.ponto.Settings.svg"

# Sanity check: ensure no temporary staging path leaked into config/wrapper files.
if grep -rnF "$STAGE" "$STAGE/usr" "$STAGE/opt/ponto/venv/pyvenv.cfg" 2>/dev/null; then
    echo "Error: a temporary build path leaked into the package!" >&2
    exit 1
fi

INSTALLED_KB=$(du -sk "$STAGE" | awk '{print $1}')

cat > "$STAGE/DEBIAN/control" <<EOF
Package: ponto
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Maintainer: Theodoro Ferreira <96368107+theodoroferreira@users.noreply.github.com>
Homepage: https://github.com/theodoroferreira/ponto
Installed-Size: $INSTALLED_KB
Depends: python3 (>= ${PY_MAJMIN}~), python3 (<< ${PY_NEXT_MINOR}~), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-adw-1, gnome-shell (>= 50~), gnome-shell (<< 51~), pulseaudio-utils, pipewire-bin, gstreamer1.0-tools, gstreamer1.0-pipewire, libglib2.0-bin
Description: Capture-invisible real-time teleprompter assistant for GNOME 50
 Real-time teleprompter and AI assistant overlay for Ubuntu with GNOME Shell 50
 on Wayland. Listens to audio, captures screen context on demand, and renders
 responses on a floating panel invisible to screenshots, recordings, and screen
 sharing.
 .
 Includes the Python engine, GTK4 settings application, and GNOME Shell
 extension (ponto@local).
EOF

cat > "$STAGE/DEBIAN/postinst" <<'SH'
#!/bin/sh
set -e

if [ "$1" = "configure" ]; then
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
    fi
    cat <<'MSG'

Ponto installed successfully!
- Open "Ponto" from the application menu to add your API key and turn the panel on.
- On the first install on Wayland, log out and back in once so GNOME loads the extension.
MSG
fi
SH
chmod 0755 "$STAGE/DEBIAN/postinst"

cat > "$STAGE/DEBIAN/postrm" <<'SH'
#!/bin/sh
set -e

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
SH
chmod 0755 "$STAGE/DEBIAN/postrm"

mkdir -p "$OUT_DIR"
chmod -R go-w "$STAGE"
DEB_PATH="$OUT_DIR/ponto_${VERSION}_${ARCH}.deb"
echo "==> Writing $DEB_PATH"
dpkg-deb --root-owner-group --build -Zzstd "$STAGE" "$DEB_PATH"

ls -lh "$DEB_PATH"
echo "Done! To install on any Ubuntu with GNOME 50:"
echo "  sudo apt install $DEB_PATH"
