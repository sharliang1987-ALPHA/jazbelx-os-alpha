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
launcher="$desktop_dir/ALPHA ASSISTANT.desktop"
source_launcher=/usr/share/applications/alpha-assistant.desktop
[ -s "$source_launcher" ] || fail "real-assistant-desktop-entry-missing"
[ -x /usr/bin/alpha-assistant ] || fail "real-assistant-executable-missing"
[ -s /usr/lib/alpha/assistant_app.py ] || fail "assistant-application-module-missing"
[ -s /usr/lib/alpha/assistant_client.py ] || fail "assistant-client-module-missing"
python3 -c 'import tkinter' >/dev/null 2>&1 || fail "python-tk-unavailable"
cp "$source_launcher" "$launcher" || fail "desktop-launcher-copy-failed"
chmod 0755 "$launcher" || fail "desktop-launcher-not-executable"
grep -Eq '^Exec=alpha-assistant

find_visible_window() {
    wanted="$1"
    ids=$("$XDOTOOL" search --onlyvisible --class "$wanted" 2>/dev/null) || return 1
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
XDOTOOL=$(command -v xdotool)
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

# Launch the installed application itself, not a substitute Rofi shortcut.
# Jan is intentionally absent in this test: the UI must remain usable and
# report the disconnected engine without crashing or blocking the desktop.
assistant_log="/tmp/alpha-assistant-smoke.log"
alpha-assistant >"$assistant_log" 2>&1 &
assistant_pid=$!
assistant_window=""
for attempt in $(seq 1 30); do
    assistant_window=$(xdotool search --onlyvisible --name 'ALPHA ASSISTANT' 2>/dev/null | head -n 1 || true)
    if [ -n "$assistant_window" ]; then
        title=$(xprop -id "$assistant_window" WM_NAME 2>/dev/null || true)
        printf '%s\\n' "$title" | grep -q 'ALPHA ASSISTANT' && break
        assistant_window=""
    fi
    kill -0 "$assistant_pid" 2>/dev/null || fail "assistant-process-exited-before-window"
    sleep 1
done
[ -n "$assistant_window" ] || {
    cat "$assistant_log" >&2
    fail "real-assistant-window-not-visible"
}
log "ALPHA_ASSISTANT_SMOKE_WINDOW_VISIBLE window=$assistant_window pid=$assistant_pid"
sleep 2
kill "$assistant_pid" 2>/dev/null || true
wait "$assistant_pid" 2>/dev/null || true

# Ask Openbox/PCManFM to display the real root menu. Do not enumerate the
# entire X11 window tree here: xwininfo -root -tree intermittently fails under
# QEMU despite successful per-window probes. The host-side QEMU test captures
# the framebuffer and OCR-verifies the actual ALPHA OS menu before proceeding.
"$TIMEOUT" 5 openbox --reconfigure >/dev/null 2>&1 || fail "openbox-reconfigure-failed"
geometry=$(xdotool getdisplaygeometry 2>/dev/null) || fail "display-geometry-unavailable"
width=$(printf '%s\n' "$geometry" | awk '{print $1}')
height=$(printf '%s\n' "$geometry" | awk '{print $2}')
case "$width:$height" in *[!0-9:]*|:*|*:) fail "invalid-display-geometry";; esac
# Click an unobstructed desktop point away from the left-side icons and bottom panel.
x=$((width - 96))
y=$((height / 2))
[ "$x" -gt 0 ] && [ "$y" -gt 0 ] || fail "invalid-desktop-click-point"
xdotool mousemove --sync "$x" "$y" || fail "right-click-pointer-move-failed"
pointer=$(xdotool getmouselocation --shell 2>/dev/null) || fail "pointer-location-unavailable"
pointer_window=$(printf '%s\n' "$pointer" | sed -n 's/^WINDOW=//p')
[ -n "$pointer_window" ] || fail "pointer-window-unavailable"
pointer_class=$("$XPROP" -id "$pointer_window" WM_CLASS 2>/dev/null || true)
if printf '%s\n' "$pointer_class" | grep -qi 'tint2'; then
    x=$((width / 2))
    y=$((height / 2))
    xdotool mousemove --sync "$x" "$y" || fail "fallback-pointer-move-failed"
fi
xdotool click 3 || fail "right-click-input-failed"
sleep 2
log "ALPHA_DESKTOP_SMOKE_CONTEXT_MENU_REQUESTED"
# The QEMU host captures this exact live frame and requires OCR to find
# "ALPHA OS". No success marker is emitted until that external assertion passes.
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
    supervisor_stopped=0
    for attempt in $(seq 1 15); do
        remaining=$(pgrep -f '[/]usr/lib/alpha/guardian/session-component-supervisor.sh' 2>/dev/null || true)
        if [ -z "$remaining" ]; then
            supervisor_stopped=1
            break
        fi
        sleep 1
    done
    [ "$supervisor_stopped" -eq 1 ] || fail "guardian-smoke-supervisor-did-not-stop"
    log "ALPHA_GUARDIAN_SMOKE_SESSION_SUPERVISOR_STOPPED"
    # Guardian must detect stale desktop probes and restart LightDM. This
    # session process intentionally remains alive until LightDM tears it down.
    while :; do sleep 5; done
fi
log "ALPHA_GUARDIAN_SMOKE_REENTRY"
exit 0
 "$launcher" || fail "desktop-launcher-does-not-start-assistant"
[ -s "$launcher" ] || fail "desktop-launcher-empty"

find_visible_window() {
    wanted="$1"
    ids=$("$XDOTOOL" search --onlyvisible --class "$wanted" 2>/dev/null) || return 1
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
XDOTOOL=$(command -v xdotool)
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

# Ask Openbox/PCManFM to display the real root menu. Do not enumerate the
# entire X11 window tree here: xwininfo -root -tree intermittently fails under
# QEMU despite successful per-window probes. The host-side QEMU test captures
# the framebuffer and OCR-verifies the actual ALPHA OS menu before proceeding.
"$TIMEOUT" 5 openbox --reconfigure >/dev/null 2>&1 || fail "openbox-reconfigure-failed"
geometry=$(xdotool getdisplaygeometry 2>/dev/null) || fail "display-geometry-unavailable"
width=$(printf '%s\n' "$geometry" | awk '{print $1}')
height=$(printf '%s\n' "$geometry" | awk '{print $2}')
case "$width:$height" in *[!0-9:]*|:*|*:) fail "invalid-display-geometry";; esac
# Click an unobstructed desktop point away from the left-side icons and bottom panel.
x=$((width - 96))
y=$((height / 2))
[ "$x" -gt 0 ] && [ "$y" -gt 0 ] || fail "invalid-desktop-click-point"
xdotool mousemove --sync "$x" "$y" || fail "right-click-pointer-move-failed"
pointer=$(xdotool getmouselocation --shell 2>/dev/null) || fail "pointer-location-unavailable"
pointer_window=$(printf '%s\n' "$pointer" | sed -n 's/^WINDOW=//p')
[ -n "$pointer_window" ] || fail "pointer-window-unavailable"
pointer_class=$("$XPROP" -id "$pointer_window" WM_CLASS 2>/dev/null || true)
if printf '%s\n' "$pointer_class" | grep -qi 'tint2'; then
    x=$((width / 2))
    y=$((height / 2))
    xdotool mousemove --sync "$x" "$y" || fail "fallback-pointer-move-failed"
fi
xdotool click 3 || fail "right-click-input-failed"
sleep 2
log "ALPHA_DESKTOP_SMOKE_CONTEXT_MENU_REQUESTED"
# The QEMU host captures this exact live frame and requires OCR to find
# "ALPHA OS". No success marker is emitted until that external assertion passes.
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
    supervisor_stopped=0
    for attempt in $(seq 1 15); do
        remaining=$(pgrep -f '[/]usr/lib/alpha/guardian/session-component-supervisor.sh' 2>/dev/null || true)
        if [ -z "$remaining" ]; then
            supervisor_stopped=1
            break
        fi
        sleep 1
    done
    [ "$supervisor_stopped" -eq 1 ] || fail "guardian-smoke-supervisor-did-not-stop"
    log "ALPHA_GUARDIAN_SMOKE_SESSION_SUPERVISOR_STOPPED"
    # Guardian must detect stale desktop probes and restart LightDM. This
    # session process intentionally remains alive until LightDM tears it down.
    while :; do sleep 5; done
fi
log "ALPHA_GUARDIAN_SMOKE_REENTRY"
exit 0
