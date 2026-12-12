#!/bin/bash
# Voice scrolling end to end in a separate headless GNOME Shell (1920x1080):
# scripts/fake_engine.py on an isolated runtime dir, ponto@local, and the
# test-only extension/tests/followprobe@local, which turns listening on, lets
# the fake engine read its answer aloud, then scrolls by hand and reads on.
# Like headless-smoke.sh, it copies ponto@local into
# ~/.local/share/gnome-shell/extensions; the probe is removed at the end.
# Usage: scripts/headless-follow-smoke.sh
set -uo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
EXT=~/.local/share/gnome-shell/extensions
RT=$(mktemp -d -p "${TMPDIR:-/tmp}" pf.XXXX)  # short: unix socket paths are limited
chmod 700 "$RT"
LOG=$(mktemp -t ponto-follow-smoke.XXXXXX)
ENGINE_LOG=$(mktemp -t ponto-follow-engine.XXXXXX)

rm -rf "$EXT/ponto@local" "$EXT/followprobe@local"
cp -r "$REPO/extension/ponto@local" "$EXT/ponto@local"
cp -r "$REPO/src/ponto/locales" "$EXT/ponto@local/locales"
glib-compile-schemas "$EXT/ponto@local/schemas"
cp -r "$REPO/extension/tests/followprobe@local" "$EXT/followprobe@local"

export XDG_RUNTIME_DIR=$RT
(cd "$REPO" && exec .venv/bin/python scripts/fake_engine.py >"$ENGINE_LOG" 2>&1) &
ENGINE=$!
sleep 2
export SMOKE_LOG=$LOG
dbus-run-session -- bash -c '
  export GSETTINGS_BACKEND=memory LANGUAGE=en
  gnome-shell --headless --virtual-monitor 1920x1080 --wayland-display ponto-follow --mode=ubuntu >"$SMOKE_LOG" 2>&1 &
  PID=$!
  sleep 8
  gnome-extensions enable ponto@local
  gnome-extensions enable followprobe@local
  sleep 75
  kill $PID; wait $PID 2>/dev/null
' >/dev/null 2>&1
kill $ENGINE 2>/dev/null; wait $ENGINE 2>/dev/null
rm -rf "$EXT/followprobe@local" "$RT"

grep -oP "FOLLOWPROBE \K.*" "$LOG"
ERRORS=$(grep -E "JS ERROR|JS WARNING|TypeError|ReferenceError|SyntaxError|Gjs-CRITICAL|FOLLOWPROBE ERROR" "$LOG" | grep -v "already disposed" || true)
[ -n "$ERRORS" ] && echo "$ERRORS" | sort | uniq -c | head -20
expect() { grep -q "FOLLOWPROBE $1" "$LOG" || { echo "missing: $1"; FAIL=1; }; }
FAIL=0
expect "following: moved=true"
expect "line: ok=true"
expect "manual: held=true"
expect "paused: held=true"
expect "reading while paused: protected=true held=true"
expect "resumed: moved=true"
expect "off: held=true"
expect "auto while reading: kept=true"
expect "auto advances on finish: current=1001"
expect "auto after finishing: current=1003"
expect "next auto, not read yet: current=1004"
expect "auto advances on pause: current=1005"
expect "auto advances on reading next: current=1006"
expect "english: Automatic.* | Error | No API key for Claude | Adapts the format: .* | Ponto settings"
expect "portuguese: Automática.* | Erro | Sem chave de API do Claude | Adapta o formato: .* | Configurações do Ponto"
expect "language change: kept=true"
expect "new answer: pos=-1 current=1002"
expect "cleared: gliding=false"
expect "DONE"
if [ -z "$ERRORS" ] && [ $FAIL = 0 ]; then rm -f "$LOG" "$ENGINE_LOG"; echo "follow smoke: OK"; exit 0; fi
echo "follow smoke: FAIL (log $LOG, engine $ENGINE_LOG)"; exit 1
