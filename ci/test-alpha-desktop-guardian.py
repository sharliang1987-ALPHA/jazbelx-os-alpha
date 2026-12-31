#!/usr/bin/env python3
"""Regression checks for single-owner ALPHA desktop startup and Guardian recovery."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "alpha-layer/config/includes.chroot"
autostart = (OVERLAY / "etc/xdg/openbox/autostart").read_text(encoding="utf-8")
guardian = (OVERLAY / "usr/local/libexec/alpha-desktop-guardian").read_text(encoding="utf-8")
packages = (ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot").read_text(encoding="utf-8")
pcmanfm = (OVERLAY / "etc/skel/.config/pcmanfm/alpha/pcmanfm.conf").read_text(encoding="utf-8")
tint2 = (OVERLAY / "etc/xdg/tint2/tint2rc").read_text(encoding="utf-8")
icon = OVERLAY / "usr/share/icons/hicolor/scalable/apps/alpha-mark.svg"
launcher_names = ("ALPHA-ASSISTANT.desktop", "ALPHA-SYSTEM-MANAGER.desktop", "ALPHA-COMMAND-CENTER.desktop")
launchers = {name: (OVERLAY / "etc/skel/Desktop" / name).read_text(encoding="utf-8") for name in launcher_names}
session_test = (ROOT / "ci/test-alpha-desktop-session.sh").read_text(encoding="utf-8")
assistant = (OVERLAY / "usr/lib/alpha/alpha_native_assistant.py").read_text(encoding="utf-8")

# Separate Guardian-managed startup from the explicit missing-Guardian fallback.
guardian_if_start = autostart.index("if [ -x /usr/local/libexec/alpha-desktop-guardian ]; then")
guardian_else = autostart.index("\nelse\n", guardian_if_start)
guardian_fi = autostart.index("\nfi\n", guardian_else)
managed_autostart = autostart[guardian_if_start:guardian_else]
fallback_autostart = autostart[guardian_else:guardian_fi]

checks = {
    "Openbox starts the session-scoped Guardian": "/usr/local/libexec/alpha-desktop-guardian" in autostart,
    "Guardian is launched before the session-ready marker": autostart.index("/usr/local/libexec/alpha-desktop-guardian") < autostart.index("ALPHA_OS_OPENBOX_SESSION_READY"),
    "Openbox does not race Guardian by launching PCManFM directly": "pcmanfm --desktop --profile=alpha" not in managed_autostart,
    "Openbox does not race Guardian by launching Tint2 directly": "tint2 -c /etc/xdg/tint2/tint2rc" not in managed_autostart,
    "Openbox does not race Guardian by launching Assistant directly": "alpha-assistant >/tmp/alpha-assistant.log" not in managed_autostart,
    "Missing Guardian fallback is explicit and logged": "ALPHA_GUARDIAN_MISSING_FALLBACK_START" in fallback_autostart and "pcmanfm --desktop --profile=alpha" in fallback_autostart and "tint2 -c /etc/xdg/tint2/tint2rc" in fallback_autostart and "alpha-assistant >/tmp/alpha-assistant.log" in fallback_autostart,
    "Guardian is a singleton within the user session": "flock -n 9" in guardian and "another Guardian instance already owns the session" in guardian,
    "Guardian waits for the X socket and validates the display": '"/tmp/.X11-unix/X$display_number"' in guardian and 'xset -display "$DISPLAY" q' in guardian,
    "Guardian checks actual mapped X11 windows": "xwininfo -display" in guardian and "window_present pcmanfm" in guardian and "window_present tint2" in guardian,
    "Guardian starts PCManFM with the ALPHA profile": "pcmanfm --desktop --profile=alpha" in guardian,
    "Guardian starts Tint2 with the shipped configuration": 'tint2 -c "$TINT2_CONFIG"' in guardian and "panel_items = LTSC" in tint2,
    "Guardian supervises ALPHA Assistant": "assistant_process_running()" in guardian and "alpha-assistant >>/tmp/alpha-assistant.log" in guardian,
    "Guardian records visible-window success and failure": "PCManFM desktop window visible" in guardian and "PCManFM did not expose a visible X11 window" in guardian and "Tint2 panel window visible" in guardian,
    "Guardian has bounded configurable startup checks": "ALPHA_GUARDIAN_START_TIMEOUT" in guardian and "ALPHA_GUARDIAN_INTERVAL" in guardian,
    "Guest image installs X11 window inspection and process tools": "x11-utils" in packages.split() and "procps" in packages.split() and "util-linux" in packages.split(),
    "PCManFM keeps its dedicated desktop profile": "pcmanfm --desktop --profile=alpha" in guardian and "[desktop]" in pcmanfm,
    "First login provisions desktop launchers": '"$HOME/Desktop/$launcher"' in autostart and "chmod +x" in autostart,
    "All three ALPHA desktop launchers are packaged": all(name in launchers for name in launcher_names) and "Exec=alpha-assistant" in launchers["ALPHA-ASSISTANT.desktop"] and "Exec=/usr/bin/python3 /usr/lib/alpha/system_manager_ui.py" in launchers["ALPHA-SYSTEM-MANAGER.desktop"] and "Exec=/usr/bin/python3 /usr/lib/alpha/command_center.py" in launchers["ALPHA-COMMAND-CENTER.desktop"],
    "Shared ALPHA launcher icon is installed": icon.is_file() and "<svg" in icon.read_text(encoding="utf-8"),
    "Guardian detects the native Assistant process": "alpha_native_assistant" in guardian,
    "Guardian monitors the Voice heartbeat without forcing microphone activation": "VOICE_HEALTH_FILE=" in guardian and "check_voice_health" in guardian and "heartbeat is stale" in guardian,
    "Guardian signals Assistant when Voice heartbeat becomes stale": "notify_assistant_voice_stale" in guardian and "kill -USR1" in guardian and "recovery signal sent to Assistant" in guardian,
    "Assistant handles Guardian signal on the Tk event loop": "signal.signal(signal.SIGUSR1" in assistant and "_poll_guardian_voice_signal" in assistant and "_guardian_voice_stale.set()" in assistant,
    "Voice stop aborts the capture stream before joining its worker": "stream.abort()" in (OVERLAY / "usr/lib/alpha/alpha_voice.py").read_text(encoding="utf-8") and "self._stream = stream" in (OVERLAY / "usr/lib/alpha/alpha_voice.py").read_text(encoding="utf-8"),
    "Voice heartbeat uses the per-user runtime directory": "XDG_RUNTIME_DIR" in guardian and "/alpha/voice-health.json" in guardian,
    "Assistant recovery is bounded by the capability supervisor": "CapabilitySupervisor" in assistant and "RecoveryPolicy(max_attempts=3" in assistant and 'self.capability_supervisor.begin_attempt("voice")' in assistant and "def _voice_recovery_exhausted(self, reason):" in assistant,
    "Assistant recovery is disabled after manual voice stop": "self.voice_user_stopping = True" in assistant and "not self.voice_user_stopping" in assistant,
    "Assistant records successful voice recovery": "ALPHA Voice recovered" in assistant and "Micrófono y reconocimiento de voz recuperados." in assistant,
    "Native Assistant exposes a local system diagnostic action": "Diagnóstico" in (OVERLAY / "usr/lib/alpha/alpha_native_assistant.py").read_text(encoding="utf-8") and "system_diagnostics.py" in (OVERLAY / "usr/lib/alpha/alpha_native_assistant.py").read_text(encoding="utf-8"),
    "Xvfb test launches the packaged Openbox autostart": 'openbox-session >"$LOG_DIR/openbox-session.log" 2>&1 &' in session_test and "etc/xdg/openbox/autostart" in session_test,
    "Xvfb test verifies visible PCManFM and Tint2 windows": "xwininfo -root -tree" in session_test and "wait_for_visible_windows" in session_test,
    "Xvfb test verifies Guardian recovery after component loss": "Guardian restauró ventanas visibles" in session_test,
}
for label, ok in checks.items():
    print(f"[{'PASS' if ok else 'FAIL'}] {label}")
if not all(checks.values()):
    raise SystemExit(1)
for path in (OVERLAY / "etc/xdg/openbox/autostart", OVERLAY / "usr/local/libexec/alpha-desktop-guardian"):
    result = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
    print(f"[{'PASS' if result.returncode == 0 else 'FAIL'}] shell syntax: {path.name}")
    if result.returncode:
        print(result.stderr)
        raise SystemExit(result.returncode)
