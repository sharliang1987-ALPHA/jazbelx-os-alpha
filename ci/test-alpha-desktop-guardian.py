#!/usr/bin/env python3
"""Regression checks for ALPHA live desktop startup and Guardian recovery."""
from pathlib import Path
import ast
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "alpha-layer/config/includes.chroot"
autostart = (OVERLAY / "etc/xdg/openbox/autostart").read_text(encoding="utf-8")
guardian = (OVERLAY / "usr/local/libexec/alpha-desktop-guardian").read_text(encoding="utf-8")
pcmanfm = (OVERLAY / "etc/skel/.config/pcmanfm/alpha/pcmanfm.conf").read_text(encoding="utf-8")
tint2 = (OVERLAY / "etc/xdg/tint2/tint2rc").read_text(encoding="utf-8")
icon = OVERLAY / "usr/share/icons/hicolor/scalable/apps/alpha-mark.svg"
launcher_names = ("ALPHA-ASSISTANT.desktop", "ALPHA-SYSTEM-MANAGER.desktop", "ALPHA-COMMAND-CENTER.desktop")
launchers = {name: (OVERLAY / "etc/skel/Desktop" / name).read_text(encoding="utf-8") for name in launcher_names}
session_test = (ROOT / "ci/test-alpha-desktop-session.sh").read_text(encoding="utf-8")
qemu_test = (ROOT / "ci/test-iso-qemu.sh").read_text(encoding="utf-8")
assistant_source = (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8")
assistant_tree = ast.parse(assistant_source)
deferred_exception_capture = []
for node in ast.walk(assistant_tree):
    if isinstance(node, ast.ExceptHandler) and node.name:
        for child in ast.walk(node):
            if isinstance(child, ast.Lambda):
                if any(isinstance(name, ast.Name) and name.id == node.name for name in ast.walk(child)):
                    deferred_exception_capture.append((node.lineno, child.lineno, node.name))

checks = {
    "Tkinter callbacks do not capture cleared exception variables": not deferred_exception_capture,
    "Openbox starts PCManFM desktop with alpha profile": "pcmanfm --desktop --profile=alpha" in autostart,
    "Openbox starts tint2 with the shipped panel configuration": "tint2 -c /etc/xdg/tint2/tint2rc" in autostart and "panel_items = LTSC" in tint2,
    "PCManFM starts in desktop-management mode with a dedicated profile": "pcmanfm --desktop --profile=alpha" in autostart and "[desktop]" in pcmanfm,
    "First login provisions desktop launchers": '"$HOME/Desktop/$launcher"' in autostart and "chmod +x" in autostart,
    "All three ALPHA desktop launchers are packaged": all(name in launchers for name in launcher_names) and "Exec=alpha-assistant" in launchers["ALPHA-ASSISTANT.desktop"] and "Exec=/usr/bin/python3 /usr/lib/alpha/system_manager_ui.py" in launchers["ALPHA-SYSTEM-MANAGER.desktop"] and "Exec=/usr/bin/python3 /usr/lib/alpha/command_center.py" in launchers["ALPHA-COMMAND-CENTER.desktop"],
    "Shared ALPHA launcher icon is installed": icon.is_file() and "<svg" in icon.read_text(encoding="utf-8"),
    "Desktop components are launched before ALPHA Assistant": autostart.index("pcmanfm --desktop --profile=alpha") < autostart.index("alpha-assistant 2>&1 | tee -a /tmp/alpha-assistant.log") and autostart.index("tint2 -c /etc/xdg/tint2/tint2rc") < autostart.index("alpha-assistant 2>&1 | tee -a /tmp/alpha-assistant.log"),
    "Openbox waits for actual PCManFM and tint2 windows before Assistant": "xwininfo -root -tree" in autostart and "ALPHA_OS_DESKTOP_VISIBLE" in autostart and autostart.index("ALPHA_OS_DESKTOP_VISIBLE") < autostart.index("alpha-assistant 2>&1 | tee -a /tmp/alpha-assistant.log"),
    "Assistant exposes a local system diagnostic action": "Diagnóstico del sistema" in (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8") and "system_diagnostics.py" in (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8"),
    "Openbox starts the real ALPHA Assistant interface after desktop readiness": "alpha-assistant 2>&1 | tee -a /tmp/alpha-assistant.log" in autostart and "ALPHA_ASSISTANT_WINDOW_VISIBLE" in autostart,
    "Assistant window probe has bounded one-second X11 checks": "timeout 1s xwininfo -root -tree" in autostart and "timeout 1s xwininfo -id" in autostart,
    "Assistant visibility probe completes within the QEMU observation window": "seq 1 45" in autostart and "seq 1 210" in qemu_test,
    "Assistant owns Guardian wake and periodic recovery": "GuardianController" in (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8") and "ensure_running" in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8"),
    "Assistant routes explicit system commands without requiring Jan": "classify_system_command" in (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8") and "guardian_wake" in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8"),
    "Desktop recovery requires a visible X11 window for success": 'state": "verified"' in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8") and "xwininfo" in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8"),
    "Assistant exposes existing system manager and monitoring tools": "open_alpha_tool" in (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8") and all(name in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8") for name in ("system_manager", "command_center", "system_monitor")),
    "Assistant implements the ALPHA tool launcher and controlled network recovery": "def open_alpha_tool" in (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8") and "restart_network_manager" in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8") and "pkexec" in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8"),
    "Assistant exposes a callable read-only system overview for resources and failed services": "def show_system_overview" in (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8") and "def system_overview" in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8") and "top_processes" in (OVERLAY / "usr/lib/alpha/system_control.py").read_text(encoding="utf-8"),
    "Guardian parses supported X display formats": 'unix:*) display_number="${DISPLAY#unix:}"' in guardian and ':*) display_number="${DISPLAY#:}"' in guardian,
    "Guardian checks the X socket and responds to the display": '"/tmp/.X11-unix/X$display_number"' in guardian and 'xset -display "$DISPLAY" q' in guardian,
    "Guardian detects missing PCManFM desktop by process arguments": 'pgrep -a -u "$USER_ID" -x pcmanfm' in guardian and "grep -F -- '--desktop'" in guardian,
    "Guardian restores PCManFM with alpha profile": "pcmanfm --desktop --profile=alpha" in guardian,
    "Guardian detects and restores tint2 with ALPHA configuration": "panel_running()" in guardian and "REPAIR: tint2 missing; restarting" in guardian and 'tint2 -c "$TINT2_CONFIG"' in guardian,
    "Guardian records desktop recovery outcomes": "OK: PCManFM desktop recovered" in guardian and "FAIL: PCManFM desktop did not remain running" in guardian,
    "Guardian records panel recovery outcomes": "OK: tint2 recovered" in guardian and "FAIL: tint2 did not remain running" in guardian,
    "Guardian supervises and recovers ALPHA Assistant": "assistant_running()" in guardian and "start_assistant" in guardian and "REPAIR: ALPHA ASSISTANT missing; starting" in guardian,
    "Guardian retries periodically": "sleep 5" in guardian,
    "Xvfb test launches the real Openbox autostart integration": 'openbox-session >"$LOG_DIR/openbox-session.log" 2>&1 &' in session_test and 'etc/xdg/openbox/autostart' in session_test,
    "Xvfb test verifies mapped X11 desktop and panel windows": "xwininfo -root -tree" in session_test and "wait_for_visible_windows" in session_test,
    "Xvfb test verifies Guardian restores visible windows after process loss": "Guardian restauró ventanas visibles" in session_test,
    "BIOS and UEFI tests require visible desktop and Assistant windows": "ALPHA_OS_DESKTOP_VISIBLE" in qemu_test and "ALPHA_ASSISTANT_WINDOW_VISIBLE" in qemu_test and "ALPHA_ASSISTANT_WINDOW_NOT_VISIBLE" in qemu_test,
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
