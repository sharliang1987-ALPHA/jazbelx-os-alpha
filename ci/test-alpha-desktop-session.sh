#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
OVERLAY="$ROOT/alpha-layer/config/includes.chroot"
LOG_DIR="$(mktemp -d)"
TEST_HOME="$LOG_DIR/home"
GUARDIAN="$OVERLAY/usr/local/libexec/alpha-desktop-guardian"
AUTOSTART="$TEST_HOME/.config/openbox/autostart"
export HOME="$TEST_HOME"
export XDG_CONFIG_HOME="$HOME/.config"
export ALPHA_TINT2_CONFIG="$OVERLAY/etc/xdg/tint2/tint2rc"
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
  [[ -n "$OPENBOX_PID" ]] && kill "$OPENBOX_PID" 2>/dev/null || true
  rm -rf "$LOG_DIR"
}
trap cleanup EXIT
for bin in openbox-session pcmanfm tint2 xset pgrep xwininfo; do
  command -v "$bin" >/dev/null || { echo "[FAIL] Falta dependencia: $bin"; exit 1; }
done
sh -n "$GUARDIAN"
sh -n "$AUTOSTART"
# Validate menu wiring, the four configured Openbox workspaces, Tint2's
# workspace pager, and the network/audio tray applets before starting X11.
python3 - "$OVERLAY" <<'PY'
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

overlay = Path(sys.argv[1])
ns = {"ob": "http://openbox.org/3.4/rc", "menu": "http://openbox.org/3.4/menu"}
rc_path = overlay / "etc/xdg/openbox/rc.xml"
menu_path = overlay / "etc/xdg/openbox/menu.xml"
tint_path = overlay / "etc/xdg/tint2/tint2rc"
launcher_path = overlay / "usr/share/applications/alpha-menu.desktop"
autostart_path = overlay / "etc/xdg/openbox/autostart"
packages_path = overlay.parent / "package-lists/alpha-core.list.chroot"

assert rc_path.is_file(), "Openbox rc.xml is missing"
rc = ET.parse(rc_path).getroot()
assert rc.find(".//ob:menu/ob:file", ns).text == "/etc/xdg/openbox/menu.xml", "Openbox menu file is not wired"
assert rc.find(".//ob:mouse/ob:context[@name='Root']/ob:mousebind[@button='Right']//ob:menu", ns) is not None, "Right-click root menu binding is missing"
assert rc.find(".//ob:keyboard/ob:keybind[@key='W-space']//ob:menu", ns) is not None, "Super+Space menu binding is missing"
workspace_names = [node.text for node in rc.findall(".//ob:desktops/ob:names/ob:name", ns)]
assert len(workspace_names) == 4, f"Expected four named workspaces, found {len(workspace_names)}"
assert workspace_names == ["Principal", "Trabajo", "Herramientas", "Secundario"], "Workspace names changed unexpectedly"

menu = ET.parse(menu_path).getroot()
assert menu.find(".//menu:menu[@id='root-menu']", ns) is not None, "ALPHA root menu is missing"
tint = tint_path.read_text(encoding="utf-8")
assert "launcher_item_app = /usr/share/applications/alpha-menu.desktop" in tint, "Tint2 menu launcher is missing"
assert "taskbar_mode = multi_desktop" in tint, "Tint2 workspace pager is not enabled"
assert "taskbar_name = 1" in tint, "Tint2 workspace names are not visible"
assert "taskbar_hide_if_empty = 0" in tint, "Empty workspaces are hidden"
launcher = launcher_path.read_text(encoding="utf-8")
assert "Exec=rofi -show drun" in launcher, "ALPHA menu launcher does not execute Rofi"
assert "Icon=/usr/share/pixmaps/alpha-menu.svg" in launcher, "ALPHA menu launcher icon path is missing"
icon_path = overlay / "usr/share/pixmaps/alpha-menu.svg"
assert icon_path.is_file() and "<svg" in icon_path.read_text(encoding="utf-8"), "ALPHA menu SVG icon is missing or invalid"
autostart = autostart_path.read_text(encoding="utf-8")
assert "nm-applet" in autostart, "NetworkManager tray applet is not started"
assert "pasystray" in autostart, "Audio tray controller is not started"
packages = packages_path.read_text(encoding="utf-8")
assert "pasystray" in packages.splitlines(), "Pasystray package is missing"
assert "pavucontrol" in packages.splitlines(), "PulseAudio volume control is missing"
print("[PASS] ALPHA menu, four workspaces, Tint2 pager, network and audio tray controls are configured")
PY
# This is the integration boundary that previously was not exercised:
# Openbox itself must discover and execute the installed autostart file.
openbox-session >"$LOG_DIR/openbox-session.log" 2>&1 &
OPENBOX_PID=$!
window_tree() { xwininfo -root -tree 2>/dev/null || true; }
wait_for_visible_windows() {
  for _ in $(seq 1 30); do
    tree="$(window_tree)"
    if printf '%s\n' "$tree" | grep -qi 'pcmanfm' && printf '%s\n' "$tree" | grep -qi 'tint2'; then
      printf '%s\n' "$tree" > "$LOG_DIR/windows.txt"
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
for launcher in ALPHA-ASSISTANT.desktop ALPHA-SYSTEM-MANAGER.desktop ALPHA-COMMAND-CENTER.desktop; do
  test -s "$HOME/Desktop/$launcher" || { echo "[FAIL] Falta lanzador: $launcher"; exit 1; }
done
echo "[PASS] Los tres lanzadores existen en el escritorio del usuario"
pkill -u "$UID" -x pcmanfm
pkill -u "$UID" -x tint2
wait_for_visible_windows || {
  echo "[FAIL] Guardian no restauró ventanas visibles tras matar PCManFM y tint2"
  echo "--- Guardian process ---"
  pgrep -a -u "$UID" -f 'alpha-desktop-guardian' || true
  echo "--- PCManFM process ---"
  pgrep -a -u "$UID" -f 'pcmanfm' || true
  echo "--- Tint2 process ---"
  pgrep -a -u "$UID" -f 'tint2' || true
  echo "--- Guardian log ---"
  cat /tmp/alpha-desktop-guardian.log 2>/dev/null || true
  echo "--- PCManFM log ---"
  cat /tmp/alpha-pcmanfm-desktop.log 2>/dev/null || true
  echo "--- Tint2 log ---"
  cat /tmp/alpha-tint2.log 2>/dev/null || true
  echo "--- X11 window tree ---"
  window_tree
  echo "--- Openbox log ---"
  cat "$LOG_DIR/openbox-session.log" 2>/dev/null || true
  exit 1
}
echo "[PASS] Guardian restauró ventanas visibles de PCManFM y tint2"
