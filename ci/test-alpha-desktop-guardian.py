#!/usr/bin/env python3
"""Regression checks for ALPHA live desktop startup and Guardian recovery."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "alpha-layer/config/includes.chroot"
autostart = (OVERLAY / "etc/xdg/openbox/autostart").read_text(encoding="utf-8")
guardian = (OVERLAY / "usr/local/libexec/alpha-desktop-guardian").read_text(encoding="utf-8")

checks = {
    "Openbox starts PCManFM desktop with alpha profile": "pcmanfm --desktop --profile=alpha" in autostart,
    "Openbox starts tint2": "tint2" in autostart,
    "Guardian is started inside the graphical session": "alpha-desktop-guardian" in autostart,
    "Guardian checks X display before recovery": '"/tmp/.X11-unix/X${DISPLAY#:}"' in guardian,
    "Guardian detects missing PCManFM desktop": "pcmanfm.*--desktop" in guardian,
    "Guardian restores PCManFM with alpha profile": "pcmanfm --desktop --profile=alpha" in guardian,
    "Guardian detects and restores tint2": "tint2" in guardian and "REPAIR: tint2 panel missing" in guardian,
    "Guardian records recovery outcomes": "OK: PCManFM desktop process recovered" in guardian and "FAIL: PCManFM desktop did not remain running" in guardian,
    "Guardian retries periodically": "sleep 8" in guardian,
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
