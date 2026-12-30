#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
GUARDIAN="$ROOT/alpha-layer/config/includes.chroot/usr/local/libexec/alpha-desktop-guardian"
LOG_DIR="$(mktemp -d)"
GUARDIAN_LOG="$LOG_DIR/guardian.log"
cleanup() {
  pkill -u "$UID" -x pcmanfm 2>/dev/null || true
  pkill -u "$UID" -x tint2 2>/dev/null || true
  [[ -n "${GUARDIAN_PID:-}" ]] && kill "$GUARDIAN_PID" 2>/dev/null || true
  [[ -n "${OPENBOX_PID:-}" ]] && kill "$OPENBOX_PID" 2>/dev/null || true
  rm -rf "$LOG_DIR"
}
trap cleanup EXIT
command -v Xvfb >/dev/null
command -v openbox >/dev/null
command -v pcmanfm >/dev/null
command -v tint2 >/dev/null
command -v xset >/dev/null
sh -n "$GUARDIAN"
openbox >/dev/null 2>&1 &
OPENBOX_PID=$!
sleep 2
DISPLAY="$DISPLAY" /bin/sh "$GUARDIAN" >"$GUARDIAN_LOG" 2>&1 &
GUARDIAN_PID=$!
wait_for_process() {
  local pattern="$1"
  for _ in $(seq 1 20); do
    pgrep -u "$UID" -f "$pattern" >/dev/null && return 0
    sleep 1
  done
  return 1
}
wait_for_process 'pcmanfm.*--desktop' || { echo "[FAIL] PCManFM no inició"; exit 1; }
wait_for_process '(^|/)tint2([[:space:]]|$)' || { echo "[FAIL] tint2 no inició"; exit 1; }
echo "[PASS] PCManFM y tint2 iniciaron en X real (Xvfb)"
pkill -u "$UID" -x pcmanfm
pkill -u "$UID" -x tint2
wait_for_process 'pcmanfm.*--desktop' || { echo "[FAIL] Guardian no recuperó PCManFM"; cat "$GUARDIAN_LOG"; exit 1; }
wait_for_process '(^|/)tint2([[:space:]]|$)' || { echo "[FAIL] Guardian no recuperó tint2"; cat "$GUARDIAN_LOG"; exit 1; }
echo "[PASS] Guardian recuperó PCManFM y tint2 tras terminarlos"
