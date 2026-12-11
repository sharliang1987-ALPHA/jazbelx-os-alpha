#!/usr/bin/env python3
"""Apply a narrow, reversible Openbox session adaptation from the installed profile.

Only launches existing user-session components and chooses wallpaper rendering.
It never changes system settings, services, drivers, kernel parameters or power policy.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PROFILE_PATH = Path(os.environ.get("ALPHA_PROFILE_PATH", "/etc/alpha-os/hardware-profile.json"))
WALLPAPER = Path("/usr/share/backgrounds/alpha-os-wallpaper.svg")
BACKGROUND = "#030411"
ALLOWED_PROFILES = {"recovery-only", "legacy", "conservative", "standard", "performance"}


def load_profile(path: Path = PROFILE_PATH) -> dict[str, Any]:
    try:
        if path.is_symlink() or not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("product") != "ALPHA OS":
            return {}
        if data.get("schema_version") != 1:
            return {}
        if data.get("approval_status") != "approved-for-installation":
            return {}
        if data.get("execution_allowed") is not False:
            return {}
        if data.get("application_status") not in {"pending-first-boot", "session-adapted"}:
            return {}
        if data.get("profile") not in ALLOWED_PROFILES:
            return {}
        return data
    except (OSError, json.JSONDecodeError):
        return {}


def build_plan(profile: dict[str, Any]) -> dict[str, Any]:
    name = profile.get("profile") if profile else "conservative"
    lightweight = name in {"recovery-only", "legacy", "conservative"}
    policy = profile.get("feature_policy", {}) if profile else {}
    return {
        "product": "ALPHA OS",
        "adapter": "alpha-session-adapter",
        "profile": name,
        "mode": "lightweight" if lightweight else "standard",
        "components": {
            "network_tray": "launch",
            "desktop_panel": "launch",
            "wallpaper_rendering": "skip" if lightweight else "allow-if-tools-available",
        },
        "feature_policy": {
            "animations": policy.get("animations", "disabled" if lightweight else "reduced"),
            "desktop_effects": policy.get("desktop_effects", "disabled" if lightweight else "hardware-dependent"),
            "background_indexing": policy.get("background_indexing", "disabled" if lightweight else "on-demand"),
        },
        "source": "approved-installed-profile" if profile else "safe-fallback-no-profile",
        "execution_scope": "current-user-session-only",
        "safety": {
            "no_system_configuration_changes": True,
            "no_service_or_security_changes": True,
            "no_driver_kernel_disk_or_power_changes": True,
        },
    }


def launch(executable: str, *args: str) -> bool:
    path = shutil.which(executable)
    if not path:
        return False
    try:
        subprocess.Popen([path, *args], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except OSError:
        return False


def start_session(plan: dict[str, Any]) -> dict[str, Any]:
    started: list[str] = []
    skipped: list[str] = []
    if launch("nm-applet"):
        started.append("nm-applet")
    else:
        skipped.append("nm-applet")
    if launch("tint2"):
        started.append("tint2")
    else:
        skipped.append("tint2")

    wallpaper_mode = plan["components"]["wallpaper_rendering"]
    if wallpaper_mode == "skip":
        launch("xsetroot", "-solid", BACKGROUND)
        skipped.append("wallpaper-rendering-low-resource-profile")
    elif WALLPAPER.is_file() and shutil.which("rsvg-convert") and shutil.which("feh"):
        output = Path(f"/tmp/alpha-os-wallpaper-{os.getuid()}.png")
        try:
            converted = subprocess.run(
                [shutil.which("rsvg-convert"), "--format=png", f"--output={output}", str(WALLPAPER)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=12, check=False,
            )
            if converted.returncode == 0 and output.is_file() and output.stat().st_size:
                applied = subprocess.run(
                    [shutil.which("feh"), "--no-fehbg", "--bg-fill", str(output)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=12, check=False,
                )
                if applied.returncode == 0:
                    started.append("wallpaper")
                else:
                    launch("xsetroot", "-solid", BACKGROUND)
                    skipped.append("feh")
            else:
                launch("xsetroot", "-solid", BACKGROUND)
                skipped.append("wallpaper-conversion-failed")
        except (OSError, subprocess.TimeoutExpired):
            launch("xsetroot", "-solid", BACKGROUND)
            skipped.append("wallpaper-conversion-failed")
        finally:
            try:
                output.unlink()
            except FileNotFoundError:
                pass
    else:
        launch("xsetroot", "-solid", BACKGROUND)
        skipped.append("wallpaper-tools-unavailable")
    return {"started": started, "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(description="Adaptar componentes opcionales de la sesión ALPHA.")
    parser.add_argument("--plan-only", action="store_true", help="Mostrar el plan sin iniciar componentes.")
    args = parser.parse_args()
    profile = load_profile()
    plan = build_plan(profile)
    if not args.plan_only:
        plan["session_result"] = start_session(plan)
    print(json.dumps(plan, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
