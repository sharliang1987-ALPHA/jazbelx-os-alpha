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

delay=2
"$LOGGER" -t alpha-session-supervisor "SUPERVISOR_STARTED"
while :; do
    "$LOGGER" -t alpha-session-supervisor "TINT2_START"
    "$TINT2" &
    tint2_pid=$!

    # Keep a live X11 responsiveness probe running while tint2 is alive.
    # A successful probe proves the X server answers requests; it does not
    # prove that the monitor is displaying pixels correctly.
    while kill -0 "$tint2_pid" 2>/dev/null; do
        if [ -n "$XSET" ] && [ -n "$TIMEOUT" ]; then
            if "$TIMEOUT" 5 "$XSET" q >/dev/null 2>&1; then
                "$LOGGER" -t alpha-session-supervisor "X11_PROBE_OK"
            else
                "$LOGGER" -p user.err -t alpha-session-supervisor "X11_PROBE_FAILED"
            fi
        fi
        sleep 15
    done

    wait "$tint2_pid"
    status=$?
    "$LOGGER" -p user.warning -t alpha-session-supervisor "TINT2_EXIT status=$status; restarting in ${delay}s"
    sleep "$delay"
    if [ "$delay" -lt 30 ]; then
        delay=$((delay * 2))
        [ "$delay" -le 30 ] || delay=30
    fi
done
