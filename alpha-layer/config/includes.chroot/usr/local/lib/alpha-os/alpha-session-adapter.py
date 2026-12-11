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


def adaptive_experience_plan() -> dict[str, Any]:
    """Collect X11 capabilities and evaluate the shared layout policy without side effects."""
    directory = Path(__file__).resolve().parent
    adapter = directory / "alpha-platform-adapter-x11.py"
    engine = directory / "alpha-adaptive-experience.py"
    if not adapter.is_file() or not engine.is_file():
        return {"status": "unavailable", "reason": "platform-adapter-or-policy-engine-missing"}
    try:
        detected = subprocess.run(
            [sys.executable, str(adapter), "--json"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=6, check=True,
        )
        normalized = json.loads(detected.stdout)
        evaluated = subprocess.run(
            [sys.executable, str(engine)],
            input=json.dumps({
                "display": normalized["display"],
                "input_methods": normalized["input_methods"],
            }),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=6, check=True,
        )
        policy = json.loads(evaluated.stdout)
        return {
            "status": "evaluated",
            "adapter": normalized.get("adapter"),
            "confidence": normalized.get("confidence", {}),
            "policy": policy,
            "shell_reflow": "not-yet-implemented",
        }
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError,
            KeyError, TypeError, ValueError):
        return {"status": "unavailable", "reason": "x11-detection-or-policy-evaluation-failed"}

def shell_layout_plan(adaptive: dict[str, Any]) -> dict[str, Any]:
    """Compose renderer-neutral shell regions from the shared adaptive policy."""
    if adaptive.get("status") != "evaluated":
        return {"status": "unavailable", "reason": "adaptive-policy-unavailable"}
    composer = Path(__file__).resolve().parent / "alpha-shell-layout.py"
    if not composer.is_file():
        return {"status": "unavailable", "reason": "shell-layout-contract-missing"}
    try:
        result = subprocess.run(
            [sys.executable, str(composer)],
            input=json.dumps(adaptive.get("policy", {})),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=6, check=True,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, TypeError, ValueError):
        return {"status": "unavailable", "reason": "shell-layout-composition-failed"}


def build_plan(profile: dict[str, Any]) -> dict[str, Any]:
    name = profile.get("profile") if profile else "conservative"
    lightweight = name in {"recovery-only", "legacy", "conservative"}
    policy = profile.get("feature_policy", {}) if profile else {}
    adaptive = adaptive_experience_plan()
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
        "adaptive_experience": adaptive,
        "shell_layout": shell_layout_plan(adaptive),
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


def adaptive_panel_config(plan: dict[str, Any], base_config: Path = Path("/etc/xdg/tint2/tint2rc")) -> tuple[str | None, str]:
    """Create a private per-session tint2 config from trusted system defaults."""
    source = base_config
    adaptive = plan.get("adaptive_experience", {})
    if adaptive.get("status") != "evaluated":
        return None, "adaptive-policy-unavailable"
    mode = adaptive.get("policy", {}).get("mode")
    layouts = {
        "handheld": {"position": "bottom center horizontal", "size": "100% 48", "padding": "8 5 8", "icon": "28"},
        "tablet": {"position": "left center vertical", "size": "64 100%", "padding": "5 8 5", "icon": "28"},
        "desktop": {"position": "bottom center horizontal", "size": "100% 42", "padding": "8 4 8", "icon": "24"},
    }
    selected = layouts.get(mode)
    if not selected or source.is_symlink() or not source.is_file():
        return None, "unsupported-layout-or-base-config-unavailable"
    try:
        lines = source.read_text(encoding="utf-8").splitlines()
        replacements = {
            "panel_position": selected["position"],
            "panel_size": selected["size"],
            "panel_padding": selected["padding"],
            "launcher_icon_size": selected["icon"],
        }
        seen = set()
        output = []
        for line in lines:
            key = line.split("=", 1)[0].strip() if "=" in line else ""
            if key in replacements:
                output.append(f"{key} = {replacements[key]}")
                seen.add(key)
            else:
                output.append(line)
        if seen != set(replacements):
            return None, "base-panel-config-missing-required-settings"
        fd, config_path = tempfile.mkstemp(prefix=f"alpha-tint2-{os.getuid()}-", suffix=".conf")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write("\n".join(output) + "\n")
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                os.unlink(config_path)
            except OSError:
                pass
            raise
        return config_path, f"{mode}-panel"
    except OSError:
        return None, "panel-config-generation-failed"

def start_session(plan: dict[str, Any]) -> dict[str, Any]:
    started: list[str] = []
    skipped: list[str] = []
    if launch("nm-applet"):
        started.append("nm-applet")
    else:
        skipped.append("nm-applet")
    panel_config, panel_mode = adaptive_panel_config(plan)
    if panel_config and launch("tint2", "-c", panel_config):
        started.append("tint2")
        started.append(panel_mode)
    elif launch("tint2"):
        started.append("tint2-default-layout")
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
