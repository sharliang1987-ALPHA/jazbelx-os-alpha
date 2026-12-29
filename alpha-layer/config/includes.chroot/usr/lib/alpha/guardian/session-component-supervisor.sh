#!/bin/sh
# ALPHA session-local supervisor: monitor X11 and repair tint2 without
# restarting LightDM. This runs as the logged-in desktop user, never as root.
set -u

LOGGER=/usr/bin/logger
TINT2=$(command -v tint2 2>/dev/null || true)
XSET=$(command -v xset 2>/dev/null || true)
TIMEOUT=$(command -v timeout 2>/dev/null || true)

if [ -z "$TINT2" ]; then
    "$LOGGER" -p user.err -t alpha-session-supervisor "TINT2_UNAVAILABLE"
    exit 0
fi

if [ -z "$XSET" ] || [ -z "$TIMEOUT" ]; then
    "$LOGGER" -p user.warning -t alpha-session-supervisor "X11_PROBE_UNAVAILABLE"
fi

probe_x11() {
    while :; do
        if [ -n "$XSET" ] && [ -n "$TIMEOUT" ]; then
            if "$TIMEOUT" 5 "$XSET" q >/dev/null 2>&1; then
                "$LOGGER" -t alpha-session-supervisor "X11_PROBE_OK"
            else
                "$LOGGER" -p user.err -t alpha-session-supervisor "X11_PROBE_FAILED"
            fi
        fi
        sleep 15
    done
}

delay=2
"$LOGGER" -t alpha-session-supervisor "SUPERVISOR_STARTED"
while :; do
    "$LOGGER" -t alpha-session-supervisor "TINT2_START"
    probe_x11 &
    probe_pid=$!
    "$TINT2"
    status=$?
    kill "$probe_pid" 2>/dev/null || true
    wait "$probe_pid" 2>/dev/null || true
    "$LOGGER" -p user.warning -t alpha-session-supervisor "TINT2_EXIT status=$status; restarting in ${delay}s"
    sleep "$delay"
    if [ "$delay" -lt 30 ]; then
        delay=$((delay * 2))
        [ "$delay" -le 30 ] || delay=30
    fi
done
