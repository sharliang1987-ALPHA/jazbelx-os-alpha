#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
GUARDIAN="$ROOT/alpha-layer/config/includes.chroot/usr/local/libexec/alpha-desktop-guardian"
LOG_DIR="$(mktemp -d)"
GUARDIAN_LOG="$LOG_DIR/guardian.log"
export ALPHA_TINT2_CONFIG="$ROOT/alpha-layer/config/includes.chroot/etc/xdg/tint2/tint2rc"
mkdir -p "$HOME/.config/pcmanfm/alpha" "$HOME/Desktop"
cp "$ROOT/alpha-layer/config/includes.chroot/etc/skel/.config/pcmanfm/alpha/pcmanfm.conf" "$HOME/.config/pcmanfm/alpha/pcmanfm.conf"
cp "$ROOT"/alpha-layer/config/includes.chroot/etc/skel/Desktop/ALPHA-*.desktop "$HOME/Desktop/"
cleanup() {
  pkill -u "$UID" -x pcmanfm 2>/dev/null || true
  pkill -u "$UID" -x tint2 2>/dev/null || true
  rm -f "$HOME/Desktop"/ALPHA-*.desktop "$HOME/.config/pcmanfm/alpha/pcmanfm.conf"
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
for launcher in ALPHA-ASSISTANT.desktop ALPHA-SYSTEM-MANAGER.desktop ALPHA-COMMAND-CENTER.desktop; do
  test -s "$HOME/Desktop/$launcher" || { echo "[FAIL] Falta icono/lanzador: $launcher"; exit 1; }
done
echo "[PASS] Los tres lanzadores están instalados en Desktop"
pkill -u "$UID" -x pcmanfm
pkill -u "$UID" -x tint2
wait_for_pcmanfm || { echo "[FAIL] Guardian no recuperó PCManFM"; cat "$GUARDIAN_LOG"; exit 1; }
wait_for_tint2 || { echo "[FAIL] Guardian no recuperó tint2"; cat "$GUARDIAN_LOG"; exit 1; }
echo "[PASS] Guardian recuperó PCManFM y tint2 tras terminarlos"
