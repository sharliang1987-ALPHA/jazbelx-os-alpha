#!/bin/sh
# Non-destructive graphical acceptance probe for the live ALPHA desktop.
# Runs as the logged-in desktop user; never elevates privileges or restarts LightDM.
set -u
LOGGER=/usr/bin/logger
log() { "$LOGGER" -t alpha-desktop-smoke "$1"; }
fail() { log "ALPHA_DESKTOP_SMOKE_FAILED reason=$1"; exit 1; }

for cmd in xprop xwininfo xdotool timeout openbox; do
    command -v "$cmd" >/dev/null 2>&1 || fail "missing-tool-$cmd"
done

desktop_dir="$HOME/Desktop"
mkdir -p "$desktop_dir" || fail "desktop-directory-unavailable"
launcher="$desktop_dir/ALPHA Assistant.desktop"
cat > "$launcher" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=ALPHA Assistant
Comment=Open the ALPHA application launcher
Exec=rofi -show drun
Icon=applications-system
Terminal=false
Categories=System;
DESKTOP
chmod 0755 "$launcher" || fail "desktop-launcher-not-created"
[ -s "$launcher" ] || fail "desktop-launcher-empty"

find_visible_window() {
    wanted="$1"
    tree=$("$TIMEOUT" 5 "$XWININFO" -root -tree 2>/dev/null) || return 1
    ids=$(printf '%s\n' "$tree" | sed -n 's/^[[:space:]]*\(0x[0-9a-fA-F][0-9a-fA-F]*\).*/\1/p')
    for wid in $ids; do
        class=$("$TIMEOUT" 3 "$XPROP" -id "$wid" WM_CLASS 2>/dev/null) || continue
        printf '%s\n' "$class" | grep -qi "$wanted" || continue
        info=$("$TIMEOUT" 3 "$XWININFO" -id "$wid" 2>/dev/null) || continue
        printf '%s\n' "$info" | grep -q 'Map State: IsViewable' || continue
        printf '%s\n' "$wid"
        return 0
    done
    return 1
}

XPROP=$(command -v xprop)
XWININFO=$(command -v xwininfo)
TIMEOUT=$(command -v timeout)
log "ALPHA_DESKTOP_SMOKE_STARTED"
# Wait for the session supervisor to create a real PCManFM desktop window.
pcmanfm_window=""
for attempt in $(seq 1 90); do
    pcmanfm_window=$(find_visible_window pcmanfm 2>/dev/null || true)
    [ -n "$pcmanfm_window" ] && break
    sleep 2
done
[ -n "$pcmanfm_window" ] || fail "pcmanfm-desktop-window-not-visible"
log "ALPHA_DESKTOP_SMOKE_PCMANFM_VISIBLE window=$pcmanfm_window"
tint2_window=""
for attempt in $(seq 1 30); do
    tint2_window=$(find_visible_window tint2 2>/dev/null || true)
    [ -n "$tint2_window" ] && break
    sleep 2
done
[ -n "$tint2_window" ] || fail "tint2-panel-window-not-visible"
log "ALPHA_DESKTOP_SMOKE_TINT2_VISIBLE window=$tint2_window"
[ -s "$launcher" ] || fail "desktop-launcher-disappeared"
log "ALPHA_DESKTOP_SMOKE_LAUNCHER_PRESENT"

# Openbox creates its menu window at startup and maps it only when invoked.
# Compare VIEWABLE windows, not newly allocated XIDs; otherwise a correctly
# opened pre-existing menu is invisible to the old new-window-only assertion.
"$TIMEOUT" 5 openbox --reconfigure >/dev/null 2>&1 || fail "openbox-reconfigure-failed"
before_file=$(mktemp) || fail "window-tree-temp-failed"
after_file=$(mktemp) || fail "window-tree-temp-failed"
trap 'rm -f "$before_file" "$after_file"' EXIT HUP INT TERM
visible_window_ids() {
    tree=$("$TIMEOUT" 5 "$XWININFO" -root -tree 2>/dev/null) || return 1
    ids=$(printf '%s\n' "$tree" | sed -n 's/^[[:space:]]*\(0x[0-9a-fA-F][0-9a-fA-F]*\).*/\1/p')
    for wid in $ids; do
        info=$("$TIMEOUT" 3 "$XWININFO" -id "$wid" 2>/dev/null) || continue
        printf '%s\n' "$info" | grep -q 'Map State: IsViewable' || continue
        printf '%s\n' "$wid"
    done | sort -u
}
visible_window_ids > "$before_file" || fail "window-tree-before-failed"
geometry=$(xdotool getdisplaygeometry 2>/dev/null) || fail "display-geometry-unavailable"
width=$(printf '%s\n' "$geometry" | awk '{print $1}')
height=$(printf '%s\n' "$geometry" | awk '{print $2}')
case "$width:$height" in *[!0-9:]*|:*|*:) fail "invalid-display-geometry";; esac
# Do not click the lower-right corner: tint2 occupies that region and
# would receive the event instead of the desktop root. Use an unobstructed
# right-side desktop point, away from the left-aligned desktop icons.
x=$((width - 96))
y=$((height / 2))
[ "$x" -gt 0 ] && [ "$y" -gt 0 ] || fail "invalid-desktop-click-point"
xdotool mousemove --sync "$x" "$y" || fail "right-click-pointer-move-failed"
# Confirm the pointer is not over the panel before sending the right-click.
pointer=$(xdotool getmouselocation --shell 2>/dev/null) || fail "pointer-location-unavailable"
pointer_window=$(printf '%s\\n' "$pointer" | sed -n 's/^WINDOW=//p')
pointer_class=$("$XPROP" -id "$pointer_window" WM_CLASS 2>/dev/null || true)
if printf '%s\\n' "$pointer_class" | grep -qi 'tint2'; then
    x=$((width / 2))
    y=$((height / 2))
    xdotool mousemove --sync "$x" "$y" || fail "fallback-pointer-move-failed"
fi
xdotool click 3 || fail "right-click-input-failed"
sleep 2
visible_window_ids > "$after_file" || fail "window-tree-after-failed"
menu_found=0
for wid in $(comm -13 "$before_file" "$after_file"); do
    info=$("$TIMEOUT" 3 "$XWININFO" -id "$wid" 2>/dev/null) || continue
    printf '%s\n' "$info" | grep -q 'Map State: IsViewable' || continue
    menu_type=$("$TIMEOUT" 3 "$XPROP" -id "$wid" _NET_WM_WINDOW_TYPE 2>/dev/null || true)
    if printf '%s\n' "$menu_type" | grep -qi 'MENU' || {
        w=$(printf '%s\n' "$info" | awk '/Width:/{print $2; exit}')
        h=$(printf '%s\n' "$info" | awk '/Height:/{print $2; exit}')
        [ "${w:-0}" -ge 100 ] && [ "${h:-0}" -ge 100 ]
    }; then
        menu_found=1
        break
    fi
done
[ "$menu_found" -eq 1 ] || fail "right-click-root-menu-not-visible"
log "ALPHA_DESKTOP_SMOKE_CONTEXT_MENU_VISIBLE"
# Leave the real popup open briefly so the host can capture and OCR it.
sleep 4
xdotool key Escape >/dev/null 2>&1 || true

# Inject one bounded component failure: terminate PCManFM and require the
# session supervisor to recreate its desktop window without restarting LightDM.
command -v pkill >/dev/null 2>&1 || fail "pkill-unavailable"
pkill -x pcmanfm || fail "pcmanfm-fault-injection-failed"
recovered_window=""
for attempt in $(seq 1 30); do
    recovered_window=$(find_visible_window pcmanfm 2>/dev/null || true)
    [ -n "$recovered_window" ] && break
    sleep 2
done
[ -n "$recovered_window" ] || fail "pcmanfm-supervisor-recovery-failed"
log "ALPHA_DESKTOP_SMOKE_PCMANFM_RECOVERED window=$recovered_window"
log "ALPHA_DESKTOP_SMOKE_READY"

# QEMU-only end-to-end Guardian test. The autostart caller gates this script
# on DMI sys_vendor=QEMU; never inject faults on physical machines.
guardian_sentinel=/tmp/alpha-desktop-smoke-guardian-injected
if [ ! -e "$guardian_sentinel" ]; then
    # Give the host enough time to capture the healthy desktop before injection.
    sleep 20
    supervisor_pids=$(pgrep -f '[/]usr/lib/alpha/guardian/session-component-supervisor.sh' 2>/dev/null || true)
    [ -n "$supervisor_pids" ] || fail "guardian-smoke-supervisor-not-found"
    : > "$guardian_sentinel" || fail "guardian-smoke-sentinel-failed"
    log "ALPHA_GUARDIAN_SMOKE_INJECTED"
    for pid in $supervisor_pids; do
        kill "$pid" 2>/dev/null || true
    done
    pkill -x pcmanfm 2>/dev/null || true
    log "ALPHA_GUARDIAN_SMOKE_SESSION_SUPERVISOR_STOPPED"
    # Guardian must detect stale desktop probes and restart LightDM. This
    # session process intentionally remains alive until LightDM tears it down.
    while :; do sleep 5; done
fi
log "ALPHA_GUARDIAN_SMOKE_REENTRY"
exit 0
