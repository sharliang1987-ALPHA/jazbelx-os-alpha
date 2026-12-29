#!/bin/sh
# ALPHA session-local supervisor. Runs as the logged-in desktop user.
# X11 health probing is independent from tint2 availability/recovery.
set -u

LOGGER=/usr/bin/logger
TINT2=$(command -v tint2 2>/dev/null || true)
XSET=$(command -v xset 2>/dev/null || true)
TIMEOUT=$(command -v timeout 2>/dev/null || true)
XPROP=$(command -v xprop 2>/dev/null || true)
XRANDR=$(command -v xrandr 2>/dev/null || true)
XWININFO=$(command -v xwininfo 2>/dev/null || true)
OPENBOX=$(command -v openbox 2>/dev/null || true)

probe_tint2_window() {
    if [ -z "$XPROP" ] || [ -z "$XWININFO" ] || [ -z "$TIMEOUT" ]; then
        "$LOGGER" -p user.err -t alpha-session-supervisor "TINT2_WINDOW_PROBE_UNAVAILABLE"
        return
    fi
    window_tree=$("$TIMEOUT" 5 "$XWININFO" -root -tree 2>/dev/null) || {
        "$LOGGER" -p user.err -t alpha-session-supervisor "TINT2_WINDOW_PROBE_UNAVAILABLE"
        return
    }
    # Inspect the complete X11 window tree, not only EWMH-managed clients.
    # Dock/panel windows may not be represented in _NET_CLIENT_LIST.
    window_ids=$(printf '%s\n' "$window_tree" |
        sed -n 's/^[[:space:]]*\(0x[0-9a-fA-F][0-9a-fA-F]*\).*/\1/p')
    for window_id in $window_ids; do
        window_class=$("$TIMEOUT" 5 "$XPROP" -id "$window_id" WM_CLASS 2>/dev/null) || {
            "$LOGGER" -p user.err -t alpha-session-supervisor "TINT2_WINDOW_PROBE_UNAVAILABLE"
            return
        }
        if printf '%s\n' "$window_class" | grep -qi 'tint2'; then
            window_info=$("$TIMEOUT" 5 "$XWININFO" -id "$window_id" 2>/dev/null) || {
                "$LOGGER" -p user.err -t alpha-session-supervisor "TINT2_WINDOW_PROBE_UNAVAILABLE"
                return
            }
            if printf '%s\n' "$window_info" | grep -q 'Map State: IsViewable'; then
                "$LOGGER" -t alpha-session-supervisor "TINT2_WINDOW_VISIBLE"
            else
                "$LOGGER" -p user.warning -t alpha-session-supervisor "TINT2_WINDOW_NOT_VISIBLE"
            fi
            return
        fi
    done
    "$LOGGER" -p user.warning -t alpha-session-supervisor "TINT2_WINDOW_MISSING"
}

probe_display_output() {
    if [ -z "$XRANDR" ] || [ -z "$TIMEOUT" ]; then
        "$LOGGER" -p user.err -t alpha-session-supervisor "DISPLAY_OUTPUT_PROBE_UNAVAILABLE"
        return
    fi
    output=$("$TIMEOUT" 5 "$XRANDR" --query 2>/dev/null) || {
        "$LOGGER" -p user.err -t alpha-session-supervisor "DISPLAY_OUTPUT_FAILED query-error"
        return
    }
    if ! printf '%s\n' "$output" | grep -q ' connected'; then
        # A disconnected output may be a transient modeset race; request the
        # kernel's preferred mode once before declaring the display unavailable.
        "$TIMEOUT" 5 "$XRANDR" --auto >/dev/null 2>&1 || true
        output=$("$TIMEOUT" 5 "$XRANDR" --query 2>/dev/null) || {
            "$LOGGER" -p user.err -t alpha-session-supervisor "DISPLAY_OUTPUT_FAILED retry-query-error"
            return
        }
    fi
    if printf '%s\n' "$output" | grep -q ' connected' &&
       printf '%s\n' "$output" | grep -Eq '^[[:space:]]+[0-9]+x[0-9]+.*\*'; then
        "$LOGGER" -t alpha-session-supervisor "DISPLAY_OUTPUT_OK"
    else
        "$LOGGER" -p user.err -t alpha-session-supervisor "DISPLAY_OUTPUT_FAILED no-active-connected-mode"
    fi
}

probe_x11() {
    while :; do
        if [ -z "$OPENBOX" ] || [ -z "$TIMEOUT" ]; then
            "$LOGGER" -p user.err -t alpha-session-supervisor "OPENBOX_CONFIG_PROBE_UNAVAILABLE"
        elif "$TIMEOUT" 5 "$OPENBOX" --reconfigure >/dev/null 2>&1; then
            "$LOGGER" -t alpha-session-supervisor "OPENBOX_CONFIG_OK"
        else
            "$LOGGER" -p user.err -t alpha-session-supervisor "OPENBOX_CONFIG_FAILED"
        fi
        probe_display_output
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
            wm_root=$("$TIMEOUT" 5 "$XPROP" -root _NET_SUPPORTING_WM_CHECK 2>/dev/null) || {
                "$LOGGER" -p user.err -t alpha-session-supervisor "OPENBOX_WM_PROBE_UNAVAILABLE"
                wm_root=""
            }
            if [ -n "$wm_root" ]; then
                wm_id=$(printf '%s\n' "$wm_root" |
                    sed -n 's/.*window id # \(0x[0-9a-fA-F]*\).*/\1/p')
                if [ -z "$wm_id" ]; then
                    "$LOGGER" -p user.err -t alpha-session-supervisor "OPENBOX_WM_FAILED"
                else
                    wm_name=$("$TIMEOUT" 5 "$XPROP" -id "$wm_id" _NET_WM_NAME 2>/dev/null) || {
                        "$LOGGER" -p user.err -t alpha-session-supervisor "OPENBOX_WM_PROBE_UNAVAILABLE"
                        wm_name=""
                    }
                    if [ -n "$wm_name" ]; then
                        if printf '%s\n' "$wm_name" | grep -qi '"Openbox'; then
                            "$LOGGER" -t alpha-session-supervisor "OPENBOX_WM_OK"
                        else
                            "$LOGGER" -p user.err -t alpha-session-supervisor "OPENBOX_WM_FAILED"
                        fi
                    fi
                fi
            fi
        fi
        probe_tint2_window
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
