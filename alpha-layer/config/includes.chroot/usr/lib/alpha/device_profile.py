#!/usr/bin/env python3
"""Privacy-conscious Linux hardware capability inventory for ALPHA OS."""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from performance_profile import classify_profile


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip() or None
    except (OSError, PermissionError):
        return None


def _first(paths: Iterable[Path]) -> str | None:
    for path in paths:
        value = _read(path)
        if value:
            return value
    return None


def _memory_kib(proc_root: Path) -> dict:
    values = {}
    raw = _read(proc_root / "meminfo") or ""
    for key in ("MemTotal", "MemAvailable"):
        match = re.search(rf"^{key}:\s+(\d+)\s+kB", raw, re.MULTILINE)
        values[key.lower()] = int(match.group(1)) if match else None
    return {
        "total_bytes": values["memtotal"] * 1024 if values["memtotal"] is not None else None,
        "available_bytes": values["memavailable"] * 1024 if values["memavailable"] is not None else None,
    }


def _chassis_class(sys_root: Path) -> str | None:
    # SMBIOS chassis types: 3 desktop, 8 portable, 9 laptop, 10 notebook,
    # 14 sub-notebook, 30 tablet, 31 convertible, 32 detachable.
    raw = _read(sys_root / "class/dmi/id/chassis_type")
    try:
        value = int(raw) if raw else None
    except ValueError:
        value = None
    mapping = {
        3: "desktop", 4: "desktop", 6: "desktop", 7: "desktop",
        8: "laptop", 9: "laptop", 10: "laptop", 14: "laptop",
        30: "tablet", 31: "convertible", 32: "tablet",
    }
    return mapping.get(value)


def _input_capabilities(sys_root: Path, proc_root: Path) -> dict:
    text = _read(proc_root / "bus/input/devices") or ""
    names = re.findall(r'^N: Name="([^"]+)"', text, re.MULTILINE)
    lower = [name.lower() for name in names]
    touch = any(any(token in name for token in ("touchscreen", "touch screen", "digitizer", "tablet")) for name in lower)
    keyboard = any("keyboard" in name or "kbd" in name for name in lower)
    pointer = any(any(token in name for token in ("mouse", "touchpad", "trackpoint")) for name in lower)
    # sysfs ABS capabilities can identify touch devices even with generic names.
    for caps in (sys_root / "class/input").glob("event*/device/capabilities/abs"):
        value = _read(caps)
        if value and value.strip("0 "):
            device_name = _first([caps.parent.parent / "name"]) or ""
            if any(token in device_name.lower() for token in ("touch", "digitizer", "tablet")):
                touch = True
    return {"keyboard": keyboard, "pointer": pointer, "touch": touch, "stylus": None, "game_controller": None}


def _battery(sys_root: Path) -> dict:
    for item in (sys_root / "class/power_supply").glob("*"):
        if _read(item / "type") == "Battery":
            status = _read(item / "status")
            capacity = _read(item / "capacity")
            try:
                percent = int(capacity) if capacity is not None else None
            except ValueError:
                percent = None
            return {"present": True, "status": status.lower() if status else None, "percent": percent}
    return {"present": False, "status": None, "percent": None}


def _display(sys_root: Path) -> dict:
    modes = []
    for item in sorted((sys_root / "class/drm").glob("card*-*/modes")):
        mode = _read(item)
        if mode:
            match = re.match(r"(\d+)x(\d+)", mode.splitlines()[0])
            if match:
                modes.append({"width": int(match.group(1)), "height": int(match.group(2))})
    return {"available_modes": modes, "orientation": None, "scale_factor": None}


def _graphics(sys_root: Path) -> list[dict]:
    adapters = []
    for item in sorted((sys_root / "class/drm").glob("card[0-9]")):
        device = item / "device"
        driver = None
        try:
            driver = (device / "driver").resolve().name
        except (OSError, RuntimeError):
            pass
        if driver:
            adapters.append({"driver": driver, "acceleration": None})
    return adapters


def _connectivity(sys_root: Path) -> dict:
    interfaces = []
    for item in sorted((sys_root / "class/net").glob("*")):
        if item.name == "lo":
            continue
        state = _read(item / "operstate")
        if state:
            interfaces.append({"type": "network-interface", "state": state})
    return {"interfaces": interfaces, "metered": None}


def _storage(sys_root: Path) -> dict:
    rotational = []
    excluded = ("loop", "ram", "zram", "dm-", "md")
    for item in sorted((sys_root / "class/block").glob("*")):
        if item.name.startswith(excluded) or (item / "partition").exists():
            continue
        value = _read(item / "queue/rotational")
        if value in ("0", "1"):
            rotational.append(value == "1")
    return {
        "device_count": len(rotational),
        "rotational_devices": sum(rotational),
        "has_rotational_storage": any(rotational) if rotational else None,
    }


def collect_profile(root: str | Path = "/", *, proc_root: str | Path | None = None,
                    sys_root: str | Path | None = None) -> dict:
    """Collect only capability/health metadata; never reads unique hardware IDs."""
    root = Path(root)
    proc = Path(proc_root) if proc_root is not None else root / "proc"
    sysfs = Path(sys_root) if sys_root is not None else root / "sys"
    chassis = _chassis_class(sysfs)
    inputs = _input_capabilities(sysfs, proc)
    battery = _battery(sysfs)
    memory = _memory_kib(proc)
    storage = _storage(sysfs)
    logical_cores = os.cpu_count()
    if chassis is None:
        if inputs["touch"]:
            chassis = "tablet"
        elif battery["present"]:
            chassis = "laptop"
        else:
            chassis = "unknown"
    return {
        "schema_version": "1.0",
        "profile_timestamp": datetime.now(timezone.utc).isoformat(),
        "device_class": chassis,
        "platform": {"os": "linux", "architecture": platform.machine() or "unknown"},
        "compute": {"cpu_logical_cores": logical_cores, "memory": memory},
        "storage": storage,
        "performance_profile": classify_profile(
            memory["total_bytes"], logical_cores, storage["has_rotational_storage"]
        ),
        "graphics": {"adapters": _graphics(sysfs), "display": _display(sysfs)},
        "input": inputs,
        "power": battery,
        "connectivity": _connectivity(sysfs),
        "sensors": {"camera": None, "microphone": None, "speaker": None, "biometrics": None},
        "confidence": {
            "device_class": "firmware" if _read(sysfs / "class/dmi/id/chassis_type") else "inferred",
            "missing_values": "null means unavailable or not safely discoverable",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Show ALPHA's local device capability profile.")
    parser.add_argument("--pretty", action="store_true", help="pretty-print JSON")
    args = parser.parse_args()
    print(json.dumps(collect_profile(), ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
