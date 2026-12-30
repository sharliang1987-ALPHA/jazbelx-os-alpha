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
for bin in Xvfb openbox pcmanfm tint2 xset pgrep; do
  command -v "$bin" >/dev/null || { echo "[FAIL] Falta dependencia: $bin"; exit 1; }
done
sh -n "$GUARDIAN"
openbox >/dev/null 2>&1 &
OPENBOX_PID=$!
sleep 2
/bin/sh "$GUARDIAN" >"$GUARDIAN_LOG" 2>&1 &
GUARDIAN_PID=$!
wait_for_pcmanfm() {
  for _ in $(seq 1 20); do
    pgrep -a -u "$UID" -x pcmanfm 2>/dev/null | grep -F -- '--desktop' >/dev/null && return 0
    sleep 1
  done
  return 1
}
wait_for_tint2() {
  for _ in $(seq 1 20); do
    pgrep -u "$UID" -x tint2 >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}
wait_for_pcmanfm || { echo "[FAIL] PCManFM no inició"; cat "$GUARDIAN_LOG"; cat /tmp/alpha-pcmanfm-desktop.log 2>/dev/null || true; exit 1; }
wait_for_tint2 || { echo "[FAIL] tint2 no inició"; cat "$GUARDIAN_LOG"; cat /tmp/alpha-tint2.log 2>/dev/null || true; exit 1; }
echo "[PASS] PCManFM y tint2 iniciaron dentro de Xvfb"
pkill -u "$UID" -x pcmanfm
pkill -u "$UID" -x tint2
wait_for_pcmanfm || { echo "[FAIL] Guardian no recuperó PCManFM"; cat "$GUARDIAN_LOG"; exit 1; }
wait_for_tint2 || { echo "[FAIL] Guardian no recuperó tint2"; cat "$GUARDIAN_LOG"; exit 1; }
echo "[PASS] Guardian recuperó PCManFM y tint2 tras terminarlos"
