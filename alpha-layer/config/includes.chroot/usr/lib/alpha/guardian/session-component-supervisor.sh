#!/bin/sh
# ALPHA session-local supervisor. Runs as the logged-in desktop user.
# X11 health probing is independent from tint2 availability/recovery.
set -u

LOGGER=/usr/bin/logger
TINT2=$(command -v tint2 2>/dev/null || true)
XSET=$(command -v xset 2>/dev/null || true)
TIMEOUT=$(command -v timeout 2>/dev/null || true)
XPROP=$(command -v xprop 2>/dev/null || true)

probe_x11() {
    while :; do
        if [ -z "$XSET" ] || [ -z "$TIMEOUT" ]; then
            "$LOGGER" -p user.err -t alpha-session-supervisor "X11_PROBE_UNAVAILABLE"
        elif "$TIMEOUT" 5 "$XSET" q >/dev/null 2>&1; then
            "$LOGGER" -t alpha-session-supervisor "X11_PROBE_OK"
        else
            "$LOGGER" -p user.err -t alpha-session-supervisor "X11_PROBE_FAILED"
        fi
        if [ -z "$XPROP" ] || [ -z "$TIMEOUT" ]; then
            "$LOGGER" -p user.err -t alpha-session-supervisor "OPENBOX_WM_PROBE_UNAVAILABLE"
        else
            wm_id=$("$TIMEOUT" 5 "$XPROP" -root _NET_SUPPORTING_WM_CHECK 2>/dev/null |
                sed -n 's/.*window id # \\(0x[0-9a-fA-F]*\\).*/\\1/p')
            if [ -n "$wm_id" ] && "$TIMEOUT" 5 "$XPROP" -id "$wm_id" _NET_WM_NAME 2>/dev/null | grep -qi '"Openbox'; then
                "$LOGGER" -t alpha-session-supervisor "OPENBOX_WM_OK"
            else
                "$LOGGER" -p user.err -t alpha-session-supervisor "OPENBOX_WM_FAILED"
            fi
        fi
        sleep 15
    done
}

"$LOGGER" -t alpha-session-supervisor "SUPERVISOR_STARTED"
probe_x11 &
probe_pid=$!

if [ -z "$TINT2" ]; then
    "$LOGGER" -p user.err -t alpha-session-supervisor "TINT2_UNAVAILABLE"
    # Keep X11 probing alive even if the panel package/process is absent.
    wait "$probe_pid"
    exit 0
fi

delay=2
while :; do
    "$LOGGER" -t alpha-session-supervisor "TINT2_START"
    "$TINT2"
    status=$?
    "$LOGGER" -p user.warning -t alpha-session-supervisor "TINT2_EXIT status=$status; restarting in ${delay}s"
    sleep "$delay"
    if [ "$delay" -lt 30 ]; then
        delay=$((delay * 2))
        [ "$delay" -le 30 ] || delay=30
    fi
done
