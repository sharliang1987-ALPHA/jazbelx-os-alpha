#!/usr/bin/env python3
"""Read-only, best-effort hardware inventory for the ALPHA OS installer."""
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
    except OSError:
        return default


def rooted(path: str) -> Path:
    return ROOT / path.lstrip("/")


def value(path: Path) -> dict[str, Any]:
    raw = read_text(path)
    return {"value": raw or None, "status": "detected" if raw else "not_available"}


def cpu_inventory() -> dict[str, Any]:
    info = read_text(rooted("/proc/cpuinfo"))
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in info.splitlines() + [""]:
        if not line.strip():
            if current:
                records.append(current)
                current = {}
            continue
        if ":" in line:
            key, val = line.split(":", 1)
            current.setdefault(key.strip().lower(), val.strip())
    fields = records[0] if records else {}
    flags = (fields.get("flags") or fields.get("features") or "").split()
    model = fields.get("model name") or fields.get("hardware") or fields.get("processor") or platform.processor()
    vendor = fields.get("vendor_id") or fields.get("cpu implementer")
    logical = os.cpu_count()
    return {
        "architecture": platform.machine() or "unknown",
        "model": model or None,
        "model_status": "detected" if model else "not_available",
        "vendor": vendor or None,
        "logical_cpus": logical,
        "physical_core_count": len({(r.get("physical id"), r.get("core id")) for r in records if r.get("physical id") is not None and r.get("core id") is not None}) or None,
        "flags": flags,
        "supports_64bit": ("lm" in flags) if flags else None,
        "virtualization": any(flag in flags for flag in ("vmx", "svm")) if flags else None,
    }


def memory_inventory() -> dict[str, Any]:
    values: dict[str, int] = {}
    for line in read_text(rooted("/proc/meminfo")).splitlines():
        match = re.match(r"^(MemTotal|MemAvailable|SwapTotal|SwapFree):\s+(\d+)", line)
        if match:
            values[match.group(1)] = int(match.group(2)) * 1024
    return {
        "total_bytes": values.get("MemTotal"),
        "available_bytes": values.get("MemAvailable"),
        "swap_total_bytes": values.get("SwapTotal"),
        "swap_free_bytes": values.get("SwapFree"),
        "status": "detected" if "MemTotal" in values else "not_available",
    }


def firmware_inventory() -> dict[str, Any]:
    efi = rooted("/sys/firmware/efi")
    dmi = rooted("/sys/class/dmi/id")
    dmi_fields = ("sys_vendor", "product_name", "product_version", "board_vendor", "board_name", "bios_vendor", "bios_version", "bios_date")
    result = {key: value(dmi / key) for key in dmi_fields}
    result.update({
        "boot_mode": "uefi" if efi.is_dir() else "bios_or_csm",
        "efi_variables_available": (efi / "efivars").is_dir(),
        "secure_boot": "unknown",
        "secure_boot_status": "requires_verification",
    })
    return result


def classify_pci(cls: str) -> str:
    if cls.startswith("0x03"): return "display"
    if cls.startswith("0x02"): return "network"
    if cls.startswith("0x04"): return "multimedia"
    if cls.startswith("0x01"): return "storage_controller"
    if cls.startswith("0x0c"): return "serial_bus"
    if cls.startswith("0x06"): return "bridge"
    return "other"


def pci_inventory() -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    base = rooted("/sys/bus/pci/devices")
    if not base.is_dir():
        return devices
    for dev in sorted(base.iterdir()):
        cls = read_text(dev / "class")
        if not cls: continue
        link = dev / "driver"
        try:
            driver = link.resolve().name if link.exists() else None
        except OSError:
            driver = None
        devices.append({
            "address": dev.name, "class": cls, "type": classify_pci(cls),
            "vendor_id": read_text(dev / "vendor") or None,
            "device_id": read_text(dev / "device") or None,
            "subsystem_vendor_id": read_text(dev / "subsystem_vendor") or None,
            "subsystem_device_id": read_text(dev / "subsystem_device") or None,
            "driver": driver,
            "driver_status": "bound" if driver else "not_bound_or_unknown",
        })
    return devices


def storage_inventory() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    base = rooted("/sys/block")
    if not base.is_dir(): return result
    for dev in sorted(base.iterdir()):
        if dev.name.startswith(("loop", "ram", "zram", "fd")): continue
        try: size = int(read_text(dev / "size")) * 512
        except ValueError: size = None
        transport = "nvme" if dev.name.startswith("nvme") else "sata_or_scsi" if dev.name.startswith(("sd", "hd")) else "other_or_unknown"
        result.append({
            "name": dev.name, "model": read_text(dev / "device/model") or None,
            "vendor": read_text(dev / "device/vendor") or None,
            "size_bytes": size, "removable": read_text(dev / "removable") == "1",
            "transport_hint": transport,
            "read_only": read_text(dev / "ro") == "1",
        })
    return result


def network_inventory() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    base = rooted("/sys/class/net")
    if not base.is_dir(): return result
    for iface in sorted(base.iterdir()):
        if iface.name == "lo": continue
        device = iface / "device"
        result.append({
            "name": iface.name, "operstate": read_text(iface / "operstate") or "unknown",
            "wireless": (iface / "wireless").exists(),
            "device_path": str(device.resolve()) if device.exists() else None,
            "mac_address": None,
        })
    return result


def class_devices(path: str, fields: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    base = rooted(path)
    if not base.is_dir(): return []
    found = []
    for item in sorted(base.iterdir()):
        entry: dict[str, Any] = {"name": item.name}
        for field in fields:
            raw = read_text(item / field)
            if raw: entry[field] = raw
        found.append(entry)
    return found


def peripheral_inventory() -> dict[str, Any]:
    return {
        "drm": class_devices("/sys/class/drm", ("status", "enabled", "modes")),
        "sound": class_devices("/sys/class/sound"),
        "input": class_devices("/sys/class/input", ("name",)),
        "usb": class_devices("/sys/bus/usb/devices", ("idVendor", "idProduct", "manufacturer", "product", "speed")),
        "bluetooth": class_devices("/sys/class/bluetooth"),
    }


def thermal_power_inventory() -> dict[str, Any]:
    thermal = []
    base = rooted("/sys/class/thermal")
    if base.is_dir():
        for zone in sorted(base.glob("thermal_zone*")):
            raw = read_text(zone / "temp")
            try: temp = int(raw) / 1000 if raw else None
            except ValueError: temp = None
            thermal.append({"name": zone.name, "type": read_text(zone / "type") or None, "temperature_c": temp})
    batteries = []
    power = rooted("/sys/class/power_supply")
    if power.is_dir():
        for item in sorted(power.iterdir()):
            kind = read_text(item / "type")
            if kind.lower() not in ("battery", "mains", "usb", "usb_c"): continue
            batteries.append({"name": item.name, "type": kind or None, "status": read_text(item / "status") or None, "capacity_percent": read_text(item / "capacity") or None})
    return {"thermal_zones": thermal, "power_supplies": batteries}


def build_inventory() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "product": "ALPHA OS",
        "collection": {"mode": "read-only", "privileged_access_required": False, "network": False, "missing_data_policy": "not_available_is_not_compatibility"},
        "system": {"architecture": platform.machine() or "unknown", "kernel": platform.release(), "os": platform.system()},
        "cpu": cpu_inventory(),
        "memory": memory_inventory(),
        "firmware": firmware_inventory(),
        "pci_devices": pci_inventory(),
        "storage": storage_inventory(),
        "network": network_inventory(),
        "peripherals": peripheral_inventory(),
        "thermal_power": thermal_power_inventory(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect a read-only ALPHA OS installer hardware inventory.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON (default).")
    parser.add_argument("--version", action="version", version="alpha-hardware-inventory 0.2.0")
    parser.parse_args()
    print(json.dumps(build_inventory(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
