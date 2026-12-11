#!/usr/bin/env python3
"""Read-only hardware inventory for ALPHA OS. Uses only Python's standard library."""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("ALPHA_SYSFS_ROOT", "/"))


def read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except (OSError, PermissionError):
        return default


def rooted(path: str) -> Path:
    return ROOT / path.lstrip("/")


def cpu_inventory() -> dict[str, Any]:
    info = read_text(rooted("/proc/cpuinfo"))
    fields: dict[str, str] = {}
    for line in info.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields.setdefault(key.strip().lower(), value.strip())
    model = fields.get("model name") or fields.get("hardware") or fields.get("processor") or platform.processor() or "Unknown"
    vendor = fields.get("vendor_id") or fields.get("cpu implementer") or "Unknown"
    flags = fields.get("flags", "").split()
    return {
        "architecture": platform.machine() or "unknown",
        "model": model,
        "vendor": vendor,
        "logical_cpus": os.cpu_count(),
        "flags": flags,
        "supports_64bit_flag": ("lm" in flags) if flags else None,
    }


def memory_inventory() -> dict[str, Any]:
    values: dict[str, int] = {}
    for line in read_text(rooted("/proc/meminfo")).splitlines():
        match = re.match(r"^(MemTotal|MemAvailable|SwapTotal):\s+(\d+)", line)
        if match:
            values[match.group(1)] = int(match.group(2)) * 1024
    return {
        "total_bytes": values.get("MemTotal"),
        "available_bytes": values.get("MemAvailable"),
        "swap_total_bytes": values.get("SwapTotal"),
    }


def firmware_inventory() -> dict[str, Any]:
    efi = rooted("/sys/firmware/efi")
    return {
        "boot_mode": "uefi" if efi.is_dir() else "bios_or_csm",
        "efi_variables_available": (efi / "efivars").is_dir(),
        "secure_boot": "unknown",
        "secure_boot_note": "Secure Boot state is not inferred from directory presence.",
    }


def pci_inventory() -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    base = rooted("/sys/bus/pci/devices")
    if not base.is_dir():
        return devices
    for dev in sorted(base.iterdir()):
        cls = read_text(dev / "class")
        if not cls:
            continue
        kind = "display" if cls.startswith("0x03") else "network" if cls.startswith("0x02") else "other"
        driver_link = dev / "driver"
        try:
            driver = driver_link.resolve().name if driver_link.exists() else None
        except OSError:
            driver = None
        devices.append({
            "address": dev.name,
            "class": cls,
            "type": kind,
            "vendor_id": read_text(dev / "vendor") or None,
            "device_id": read_text(dev / "device") or None,
            "driver": driver,
        })
    return devices


def storage_inventory() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    base = rooted("/sys/block")
    if not base.is_dir():
        return result
    for dev in sorted(base.iterdir()):
        if dev.name.startswith(("loop", "ram", "zram")):
            continue
        sectors = read_text(dev / "size")
        try:
            size_bytes = int(sectors) * 512
        except ValueError:
            size_bytes = None
        result.append({
            "name": dev.name,
            "model": read_text(dev / "device/model") or None,
            "size_bytes": size_bytes,
            "removable": read_text(dev / "removable") == "1",
        })
    return result


def network_inventory() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    base = rooted("/sys/class/net")
    if not base.is_dir():
        return result
    for iface in sorted(base.iterdir()):
        if iface.name == "lo":
            continue
        result.append({
            "name": iface.name,
            "mac_address": read_text(iface / "address") or None,
            "operstate": read_text(iface / "operstate") or "unknown",
            "wireless": (iface / "wireless").exists(),
            "device_path": str((iface / "device").resolve()) if (iface / "device").exists() else None,
        })
    return result


def build_inventory() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "collection": {"mode": "read-only", "privileged_access_required": False},
        "system": {
            "architecture": platform.machine() or "unknown",
            "kernel": platform.release(),
            "os": platform.system(),
        },
        "cpu": cpu_inventory(),
        "memory": memory_inventory(),
        "firmware": firmware_inventory(),
        "pci_devices": pci_inventory(),
        "storage": storage_inventory(),
        "network": network_inventory(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect a read-only ALPHA OS hardware inventory.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON (default).")
    parser.add_argument("--version", action="version", version="alpha-hardware-inventory 0.1.0")
    parser.parse_args()
    print(json.dumps(build_inventory(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
