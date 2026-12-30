#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
OVERLAY="$ROOT/alpha-layer/config/includes.chroot"
LOG_DIR="$(mktemp -d)"
export LOG_DIR
TEST_HOME="$LOG_DIR/home"
GUARDIAN="$OVERLAY/usr/local/libexec/alpha-desktop-guardian"
AUTOSTART="$TEST_HOME/.config/openbox/autostart"
export HOME="$TEST_HOME"
export XDG_CONFIG_HOME="$HOME/.config"
export ALPHA_TINT2_CONFIG="$OVERLAY/etc/xdg/tint2/tint2rc"
export ALPHA_GUARDIAN_PATH="$GUARDIAN"
export ALPHA_ASSISTANT_SOURCE="$OVERLAY/usr/lib/alpha/assistant_app.py"
mkdir -p "$LOG_DIR/bin"
# Run the actual packaged ALPHA ASSISTANT source, not a mock window. The argv0
# alias preserves Guardian's production process-detection contract in this test.
cat > "$LOG_DIR/bin/alpha-assistant" <<'SH'
#!/bin/bash
exec -a /usr/lib/alpha/assistant_app.py /usr/bin/python3 "$ALPHA_ASSISTANT_SOURCE"
SH
chmod +x "$LOG_DIR/bin/alpha-assistant"
export PATH="$LOG_DIR/bin:$PATH"
mkdir -p "$HOME/.config/openbox" "$HOME/.config/pcmanfm/alpha" "$HOME/Desktop"
cp "$OVERLAY/etc/skel/.config/pcmanfm/alpha/pcmanfm.conf" "$HOME/.config/pcmanfm/alpha/pcmanfm.conf"
cp "$OVERLAY"/etc/skel/Desktop/ALPHA-*.desktop "$HOME/Desktop/"
# Run the packaged Openbox autostart, redirecting only image paths that belong
# to the installed ISO into this repository overlay for the isolated CI test.
sed \
  -e "s|/etc/skel|$OVERLAY/etc/skel|g" \
  -e "s|/usr/local/libexec/alpha-desktop-guardian|$GUARDIAN|g" \
  "$OVERLAY/etc/xdg/openbox/autostart" > "$AUTOSTART"
chmod +x "$AUTOSTART"
OPENBOX_PID=""
cleanup() {
  pkill -u "$UID" -x pcmanfm 2>/dev/null || true
  pkill -u "$UID" -x tint2 2>/dev/null || true
  pkill -u "$UID" -f '[/]usr/lib/alpha/assistant_app.py' 2>/dev/null || true
  pkill -u "$UID" -f '[/]alpha-desktop-guardian' 2>/dev/null || true
  [[ -n "$OPENBOX_PID" ]] && kill "$OPENBOX_PID" 2>/dev/null || true
  rm -rf "$LOG_DIR"
}
trap cleanup EXIT
for bin in openbox-session pcmanfm tint2 xset pgrep xwininfo; do
  command -v "$bin" >/dev/null || { echo "[FAIL] Falta dependencia: $bin"; exit 1; }
done
sh -n "$GUARDIAN"
sh -n "$AUTOSTART"
# This is the integration boundary that previously was not exercised:
# Openbox itself must discover and execute the installed autostart file.
openbox-session >"$LOG_DIR/openbox-session.log" 2>&1 &
OPENBOX_PID=$!
window_tree() { timeout 2s xwininfo -root -tree 2>/dev/null || true; }
x11_window_visible() {
  local pattern="$1" tree line id info
  tree="$(window_tree)"
  while IFS= read -r line; do
    id="$(awk '{print $1}' <<<"$line")"
    [[ "$id" == 0x* ]] || continue
    grep -qi -- "$pattern" <<<"$line" || continue
    info="$(timeout 2s xwininfo -id "$id" 2>/dev/null || true)"
    grep -q 'Map State: IsViewable' <<<"$info" && return 0
  done <<<"$tree"
  return 1
}
wait_for_visible_windows() {
  for _ in $(seq 1 90); do
    if x11_window_visible 'pcmanfm' && x11_window_visible 'tint2'; then
      window_tree > "$LOG_DIR/windows.txt"
      return 0
    fi
    sleep 1
  done
  return 1
}
wait_for_visible_windows || {
  echo "[FAIL] Openbox no presentó ventanas visibles de PCManFM y tint2"
  echo "--- árbol X11 ---"; window_tree
  echo "--- autostart ---"; cat "$AUTOSTART"
  echo "--- Guardian ---"; cat /tmp/alpha-desktop-guardian.log 2>/dev/null || true
  echo "--- PCManFM ---"; cat /tmp/alpha-pcmanfm-desktop.log 2>/dev/null || true
  echo "--- tint2 ---"; cat /tmp/alpha-tint2.log 2>/dev/null || true
  echo "--- Openbox ---"; cat "$LOG_DIR/openbox-session.log"
  exit 1
}
echo "[PASS] Openbox ejecutó autostart y X11 muestra PCManFM y tint2"
assistant_ready=0
for _ in $(seq 1 30); do
  tree="$(window_tree)"
  if x11_window_visible 'ALPHA ASSISTANT' && pgrep -a -u "$UID" -f '[/]alpha-desktop-guardian' >/dev/null 2>&1; then
    assistant_ready=1
    break
  fi
  sleep 1
done
if [[ "$assistant_ready" -ne 1 ]]; then
  echo "[FAIL] Assistant no abrió su ventana o no despertó Guardian"
  window_tree
  cat /tmp/alpha-guardian-wake.log 2>/dev/null || true
  exit 1
fi
echo "[PASS] ALPHA ASSISTANT abrió su ventana y despertó Guardian"
for launcher in ALPHA-ASSISTANT.desktop ALPHA-SYSTEM-MANAGER.desktop ALPHA-COMMAND-CENTER.desktop; do
  test -s "$HOME/Desktop/$launcher" || { echo "[FAIL] Falta lanzador: $launcher"; exit 1; }
done
echo "[PASS] Los tres lanzadores existen en el escritorio del usuario"
pkill -u "$UID" -x pcmanfm
pkill -u "$UID" -x tint2
wait_for_visible_windows || {
  echo "[FAIL] Guardian no restauró ventanas visibles tras matar PCManFM y tint2"
  cat /tmp/alpha-desktop-guardian.log 2>/dev/null || true
  window_tree
  exit 1
}
echo "[PASS] Guardian restauró ventanas visibles de PCManFM y tint2"
