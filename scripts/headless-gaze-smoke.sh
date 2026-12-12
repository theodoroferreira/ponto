#!/bin/bash
# Gaze tracking end to end in a separate headless GNOME Shell (1920x1080):
# scripts/fake_engine.py on an isolated runtime dir, ponto@local, and the
# test-only extension/tests/gazeprobe@local, which turns tracking on (opens
# the calibration), lets the fake calibration finish, follows the fake gaze,
# moves the panel by hand, then opens and cancels a calibration.
# Like headless-smoke.sh, it copies ponto@local into
# ~/.local/share/gnome-shell/extensions; the probe is removed at the end.
# Usage: scripts/headless-gaze-smoke.sh
set -uo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
EXT=~/.local/share/gnome-shell/extensions
RT=$(mktemp -d -p "${TMPDIR:-/tmp}" pg.XXXX)  # short: unix socket paths are limited
chmod 700 "$RT"
LOG=$(mktemp -t ponto-gaze-smoke.XXXXXX)
ENGINE_LOG=$(mktemp -t ponto-gaze-engine.XXXXXX)

rm -rf "$EXT/ponto@local" "$EXT/gazeprobe@local"
cp -r "$REPO/extension/ponto@local" "$EXT/ponto@local"
cp -r "$REPO/src/ponto/locales" "$EXT/ponto@local/locales"
glib-compile-schemas "$EXT/ponto@local/schemas"
cp -r "$REPO/extension/tests/gazeprobe@local" "$EXT/gazeprobe@local"

export XDG_RUNTIME_DIR=$RT
(cd "$REPO" && exec .venv/bin/python scripts/fake_engine.py >"$ENGINE_LOG" 2>&1) &
ENGINE=$!
sleep 2
export SMOKE_LOG=$LOG
dbus-run-session -- bash -c '
  export GSETTINGS_BACKEND=memory LANGUAGE=en
  gnome-shell --headless --virtual-monitor 1920x1080 --wayland-display ponto-gaze --mode=ubuntu >"$SMOKE_LOG" 2>&1 &
  PID=$!
  sleep 8
  gnome-extensions enable ponto@local
  gnome-extensions enable gazeprobe@local
  sleep 36
  kill $PID; wait $PID 2>/dev/null
' >/dev/null 2>&1
kill $ENGINE 2>/dev/null; wait $ENGINE 2>/dev/null
rm -rf "$EXT/gazeprobe@local" "$RT"

grep -oP "GAZEPROBE \K.*" "$LOG"
ERRORS=$(grep -E "JS ERROR|JS WARNING|TypeError|ReferenceError|SyntaxError|Gjs-CRITICAL|GAZEPROBE ERROR" "$LOG" | grep -v "already disposed" || true)
[ -n "$ERRORS" ] && echo "$ERRORS" | sort | uniq -c | head -20
expect() { grep -q "GAZEPROBE $1" "$LOG" || { echo "missing: $1"; FAIL=1; }; }
FAIL=0
expect "after toggle: wanted=true calibrating=true rootVisible=false"
expect "after calibration: wanted=true calibrating=false toast=Calibrated · error ~120 px rootVisible=true children=1"
expect "following: .* follow=true status=Idle gaze=green"
expect "after manual move: wanted=false"
expect "cancelled: calibrating=false wanted=false rootVisible=true children=1"
expect "DONE"
if [ -z "$ERRORS" ] && [ $FAIL = 0 ]; then rm -f "$LOG" "$ENGINE_LOG"; echo "gaze smoke: OK"; exit 0; fi
echo "gaze smoke: FAIL (log $LOG, engine $ENGINE_LOG)"; exit 1
