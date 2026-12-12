#!/bin/bash
# Load extension/ponto@local in a separate headless GNOME Shell and fail on JS errors.
# Does not touch the running desktop session (settings live in memory), but it
# does copy the extension into ~/.local/share/gnome-shell/extensions.
# Usage: scripts/headless-smoke.sh [seconds]
set -euo pipefail
SECS=${1:-5}
UUID=ponto@local
REPO=$(cd "$(dirname "$0")/.." && pwd)
DEST=~/.local/share/gnome-shell/extensions/$UUID
LOG=$(mktemp -t ponto-smoke.XXXXXX)
INFO=$(mktemp -t ponto-smoke-info.XXXXXX)

[ -d "$REPO/extension/$UUID" ] || { echo "smoke: extension/$UUID not found"; exit 1; }
rm -rf "$DEST" && mkdir -p "$DEST" && cp -r "$REPO/extension/$UUID/." "$DEST/"
cp -r "$REPO/src/ponto/locales" "$DEST/locales"
[ -d "$DEST/schemas" ] && glib-compile-schemas "$DEST/schemas"

export SMOKE_SECS=$SECS SMOKE_LOG=$LOG SMOKE_INFO=$INFO SMOKE_UUID=$UUID SMOKE_SCHEMAS=$DEST/schemas
dbus-run-session -- bash -c '
  export GSETTINGS_BACKEND=memory
  gnome-shell --headless --virtual-monitor 1280x720 --wayland-display ponto-smoke --mode=ubuntu >"$SMOKE_LOG" 2>&1 &
  PID=$!
  sleep 8
  gnome-extensions enable "$SMOKE_UUID" >>"$SMOKE_INFO" 2>&1 || true
  sleep 2
  gsettings --schemadir "$SMOKE_SCHEMAS" set org.gnome.shell.extensions.ponto dock-order "['"'"'gear'"'"','"'"'listen'"'"','"'"'ask'"'"','"'"'status'"'"','"'"'assistant'"'"','"'"'grip'"'"','"'"'gaze'"'"','"'"'capture'"'"']" >>"$SMOKE_INFO" 2>&1 || true
  gsettings --schemadir "$SMOKE_SCHEMAS" set org.gnome.shell.extensions.ponto dock-hidden "['"'"'capture'"'"','"'"'grip'"'"']" >>"$SMOKE_INFO" 2>&1 || true
  gsettings --schemadir "$SMOKE_SCHEMAS" set org.gnome.shell.extensions.ponto dock-height "'"'"'compact'"'"'" >>"$SMOKE_INFO" 2>&1 || true
  sleep "$SMOKE_SECS"
  gnome-extensions info "$SMOKE_UUID" >>"$SMOKE_INFO" 2>&1 || true
  kill $PID; wait $PID 2>/dev/null || true
' >/dev/null 2>&1

STATE=$(grep -m1 -oP "State: \K\w+" "$INFO" || echo MISSING)
ERRORS=$(grep -E "JS ERROR|JS WARNING|TypeError|ReferenceError|SyntaxError|Gjs-CRITICAL" "$LOG" | grep -v "already disposed" || true)
echo "smoke: state=$STATE log=$LOG"
if [ -n "$ERRORS" ]; then echo "$ERRORS" | sort | uniq -c | head -20; fi
[ "$STATE" = ACTIVE ] && [ -z "$ERRORS" ] && { rm -f "$INFO"; [ -n "${SMOKE_KEEP_LOG:-}" ] || rm -f "$LOG"; echo "smoke: OK"; exit 0; }
cat "$INFO"; rm -f "$INFO"; echo "smoke: FAIL"; exit 1
