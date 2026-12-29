#!/bin/sh
# ALPHA session-local supervisor: repair tint2 without restarting LightDM.
set -u

LOGGER=/usr/bin/logger
TINT2=$(command -v tint2 2>/dev/null || true)
if [ -z "$TINT2" ]; then
    "$LOGGER" -p user.err -t alpha-session-supervisor "TINT2_UNAVAILABLE"
    exit 0
fi

delay=2
"$LOGGER" -t alpha-session-supervisor "SUPERVISOR_STARTED"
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
