#!/usr/bin/env python3
"""Read-only target-disk inventory for the ALPHA OS installer.

Never opens block devices. Uses sysfs and procfs metadata only. A disk is
selectable only when the live boot medium is positively identified and the
disk is neither that medium nor an ancestor of any mounted/swapped device.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

SYS_BLOCK = Path(os.environ.get("ALPHA_SYS_BLOCK", "/sys/class/block"))
SYS_DEV_BLOCK = Path(os.environ.get("ALPHA_SYS_DEV_BLOCK", "/sys/dev/block"))
PROC_MOUNTINFO = Path(os.environ.get("ALPHA_PROC_MOUNTINFO", "/proc/self/mountinfo"))
PROC_SWAPS = Path(os.environ.get("ALPHA_PROC_SWAPS", "/proc/swaps"))
PROC_CMDLINE = Path(os.environ.get("ALPHA_PROC_CMDLINE", "/proc/cmdline"))
DEV_DISK_BY_ID = Path(os.environ.get("ALPHA_DEV_DISK_BY_ID", "/dev/disk/by-id"))
LIVE_MOUNTPOINTS = {"/run/live/medium", "/lib/live/mount/medium", "/lib/live/mount/rootfs"}

def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except (OSError, UnicodeError):
        return None

def unescape_mount(value: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), value)

def sysfs_block_path(name: str) -> Path:
    return SYS_BLOCK / name

def parent_disk(name: str) -> str:
    node = sysfs_block_path(name)
    part = read_text(node / "partition")
    if part is None:
        return name
    try:
        resolved = node.resolve(strict=True)
        parent = resolved.parent.name
        return parent if parent and parent != "block" else name
    except OSError:
        # Common partition naming fallback is deliberately narrow.
        match = re.match(r"^(nvme\d+n\d+|mmcblk\d+|sd[a-z]+|vd[a-z]+|xvd[a-z]+)p?\d+$", name)
        return match.group(1) if match else name

def device_ancestors(major_minor: str) -> set[str]:
    result: set[str] = set()
    try:
        link = (SYS_DEV_BLOCK / major_minor).resolve(strict=True)
        name = link.name
        result.add(name)
        result.add(parent_disk(name))
    except OSError:
        pass
    return result


def stable_ids(name: str) -> list[str]:
    """Return persistent /dev/disk/by-id aliases resolving to this kernel device."""
    found: list[str] = []
    try:
        entries = sorted(DEV_DISK_BY_ID.iterdir(), key=lambda p: p.name)
    except OSError:
        return found
    for entry in entries:
        try:
            if entry.resolve(strict=True).name == name:
                found.append(entry.name)
        except OSError:
            continue
    return found

def topology(name: str) -> dict[str, Any]:
    """Inspect sysfs holder/slave relationships without opening block devices."""
    node = sysfs_block_path(name)
    def names(directory: Path) -> list[str]:
        try:
            return sorted(item.name for item in directory.iterdir())
        except OSError:
            return []
    holders = names(node / "holders")
    slaves = names(node / "slaves")
    reasons: list[str] = []
    if holders:
        reasons.append("La unidad participa en un volumen compuesto (holders: " + ", ".join(holders) + ").")
    if slaves:
        reasons.append("La unidad es un dispositivo lógico construido sobre otros discos (slaves: " + ", ".join(slaves) + ").")
    if name.lower().startswith(("md", "dm-", "loop", "zram")):
        reasons.append("Es un dispositivo RAID, device-mapper o virtual; no es un disco físico destino.")
    return {"holders": holders, "slaves": slaves, "reasons": reasons}

def classify_mount_role(mountpoint: str, filesystem: str) -> tuple[str, str]:
    """Classify a mount's apparent role from mount metadata only; never identify an OS."""
    normalized = mountpoint.rstrip("/") or "/"
    if normalized in LIVE_MOUNTPOINTS:
        return "live-installation-media", "high"
    if normalized in {"/boot/efi", "/efi"}:
        if filesystem.lower() in {"vfat", "fat", "fat32", "msdos"}:
            return "efi-system-partition-mount", "medium"
        return "efi-mountpoint-unverified-filesystem", "low"
    if normalized == "/boot":
        return "boot-partition-mount", "medium"
    if normalized == "/":
        return "root-filesystem-mount", "medium"
    if normalized == "/home" or normalized.startswith(("/home/", "/srv/", "/var/")):
        return "system-or-user-data-mount", "low"
    if normalized.startswith(("/mnt/", "/media/")):
        return "manually-mounted-volume", "low"
    return "other-mounted-filesystem", "low"

def mount_devices() -> tuple[set[str], set[str], list[dict[str, str]]]:
    mounted: set[str] = set()
    live: set[str] = set()
    entries: list[dict[str, str]] = []
    raw = read_text(PROC_MOUNTINFO)
    if raw is None:
        return mounted, live, entries
    for line in raw.splitlines():
        fields = line.split()
        try:
            separator = fields.index("-")
            major_minor = fields[2]
            mountpoint = unescape_mount(fields[4])
            mount_options = fields[5]
            filesystem = fields[separator + 1]
            source = unescape_mount(fields[separator + 2])
        except (ValueError, IndexError):
            continue
        # Ignore pseudo filesystems (major:minor still maps only when backed by block).
        ancestors = device_ancestors(major_minor)
        if ancestors:
            mounted.update(ancestors)
            if mountpoint in LIVE_MOUNTPOINTS:
                live.update(ancestors)
        role, role_confidence = classify_mount_role(mountpoint, filesystem)
        entries.append({
            "mountpoint": mountpoint,
            "source": source,
            "major_minor": major_minor,
            "filesystem": filesystem,
            "read_only": "ro" in mount_options.split(","),
            "mount_role": role,
            "role_confidence": role_confidence,
            "operating_system": "not-determined",
        })
    return mounted, live, entries

def swap_devices() -> set[str]:
    result: set[str] = set()
    raw = read_text(PROC_SWAPS)
    if not raw:
        return result
    for line in raw.splitlines()[1:]:
        fields = line.split()
        if not fields:
            continue
        name = Path(fields[0]).name
        result.add(name)
        result.add(parent_disk(name))
    return result

def identify_live_media(live: set[str]) -> tuple[str, str]:
    cmdline = read_text(PROC_CMDLINE) or ""
    has_live_boot = "boot=live" in cmdline or "boot=casper" in cmdline
    if not has_live_boot:
        return "unknown", "No se pudo confirmar que el sistema se inició desde un medio Live."
    if len(live) == 1:
        live_partition = next(iter(live))
        return parent_disk(live_partition), "Medio Live identificado por su punto de montaje."
    if len(live) > 1:
        parents = {parent_disk(name) for name in live}
        if len(parents) == 1:
            return next(iter(parents)), "Medio Live identificado; varias particiones pertenecen al mismo disco."
        return "unknown", "Se detectaron varios posibles medios Live; selección bloqueada."
    return "unknown", "El arranque parece Live, pero no se pudo vincular el medio a un disco físico."

def partition_details(
    nodes: list[Path], disk_name: str, mounted: set[str], swaps: set[str],
    mount_entries: list[dict[str, str]],
) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for node in nodes:
        name = node.name
        number = read_text(node / "partition")
        if number is None or parent_disk(name) != disk_name:
            continue
        sectors = read_text(node / "size")
        try:
            size_bytes = int(sectors) * 512 if sectors is not None else None
        except ValueError:
            size_bytes = None
        major_minor = read_text(node / "dev")
        partition_mounts = [
            {key: entry[key] for key in ("mountpoint", "filesystem", "read_only", "source", "mount_role", "role_confidence", "operating_system")}
            for entry in mount_entries
            if major_minor and entry.get("major_minor") == major_minor
        ]
        reasons: list[str] = []
        if name in mounted:
            reasons.append("Partición montada; no utilizable como destino.")
        if name in swaps:
            reasons.append("Partición usada como swap.")
        details.append({
            "name": name,
            "device_path": "/dev/" + name,
            "partition_number": number,
            "size_bytes": size_bytes,
            "stable_ids": stable_ids(name),
            "mounted": name in mounted,
            "swap_active": name in swaps,
            "mounts": partition_mounts,
            "filesystem": "mountinfo-only" if partition_mounts else "not-inspected-read-only-policy",
            "operating_system": "not-determined",
            "blocked_reasons": reasons,
        })
    return sorted(details, key=lambda item: int(item["partition_number"]) if str(item["partition_number"]).isdigit() else 0)

def inventory() -> dict[str, Any]:
    mounted, live, mount_entries = mount_devices()
    swaps = swap_devices()
    live_disk, live_reason = identify_live_media(live)
    disks: list[dict[str, Any]] = []
    try:
        nodes = sorted(SYS_BLOCK.iterdir(), key=lambda p: p.name)
    except OSError:
        nodes = []
    for node in nodes:
        name = node.name
        if read_text(node / "partition") is not None:
            continue
        if name.startswith(("loop", "ram", "zram", "dm-")):
            continue
        sectors = read_text(node / "size")
        try:
            size_bytes = int(sectors) * 512 if sectors is not None else None
        except ValueError:
            size_bytes = None
        removable = read_text(node / "removable")
        read_only = read_text(node / "ro")
        model = read_text(node / "device/model") or read_text(node / "device/name")
        vendor = read_text(node / "device/vendor")
        serial = read_text(node / "device/serial")
        transport = None
        try:
            transport = node.resolve(strict=True).parent.name
        except OSError:
            pass
        protected_reasons: list[str] = []
        aliases = stable_ids(name)
        layers = topology(name)
        protected_reasons.extend(layers["reasons"])
        if not aliases:
            protected_reasons.append("No se encontró un identificador persistente /dev/disk/by-id para esta unidad.")
        if live_disk == "unknown":
            protected_reasons.append("No se pudo identificar con certeza el medio de arranque Live.")
        elif name == live_disk or name in live:
            protected_reasons.append("Es el medio desde el que se inició ALPHA Live.")
        if name in mounted:
            protected_reasons.append("Contiene un sistema de archivos montado.")
        if name in swaps:
            protected_reasons.append("Contiene un área de intercambio activa.")
        if read_only == "1":
            protected_reasons.append("El dispositivo está marcado como solo lectura.")
        if size_bytes is None or size_bytes <= 0:
            protected_reasons.append("No se pudo determinar la capacidad de la unidad.")
        disks.append({
            "name": name,
            "device_path": "/dev/" + name,
            "model": model,
            "vendor": vendor,
            "serial": serial,
            "stable_ids": aliases,
            "topology": {"holders": layers["holders"], "slaves": layers["slaves"]},
            "partitions": partition_details(nodes, name, mounted, swaps, mount_entries),
            "transport_hint": transport,
            "size_bytes": size_bytes,
            "removable": removable == "1" if removable in {"0", "1"} else None,
            "read_only": read_only == "1" if read_only in {"0", "1"} else None,
            "is_live_media": name == live_disk if live_disk != "unknown" else None,
            "mounted": name in mounted,
            "swap_active": name in swaps,
            "selectable": not protected_reasons,
            "blocked_reasons": protected_reasons,
            "identity_confidence": "persistent-by-id" if aliases else "unstable-kernel-device-name",
        })
    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "phase": "installer-target-inventory",
        "decision_scope": "read-only-inventory",
        "live_media": {"status": "identified" if live_disk != "unknown" else "unknown",
                       "disk": None if live_disk == "unknown" else live_disk,
                       "reason": live_reason},
        "disks": disks,
        "mounts": mount_entries,
        "safety": {
            "read_only": True,
            "block_devices_opened": False,
            "disk_writes": False,
            "partition_table_read": False,
            "partition_changes": False,
            "formatting": False,
            "automatic_selection": False,
            "unknown_live_media_blocks_all_targets": True,
            "stable_identity_required_for_candidate": True,
            "composite_storage_is_blocked": True,
        },
        "limitations": [
            "La elegibilidad es preliminar; no certifica salud, compatibilidad ni capacidad de arranque.",
            "Los alias /dev/disk/by-id se muestran como identidad persistente; si faltan, la unidad queda bloqueada.",
            "Los dispositivos con relaciones sysfs holders/slaves o nombres RAID/device-mapper quedan bloqueados.",
            "La detección completa de miembros LVM/RAID, multipath y cifrado requiere validación en hardware real.",
            "Las particiones se enumeran desde sysfs; no se inspeccionan firmas, sistemas de archivos ni instalaciones de otros sistemas operativos.",
            "Si el medio Live no puede identificarse, todas las unidades quedan bloqueadas.",
            "La interfaz y el backend de instalación todavía no ejecutan operaciones sobre discos.",
        ],
    }

def main() -> int:
    parser = argparse.ArgumentParser(description="Inventario de destinos ALPHA OS en solo lectura.")
    parser.add_argument("--pretty", action="store_true")
    parser.parse_args()
    result = inventory()
    print(json.dumps(result, ensure_ascii=False, indent=2 if "--pretty" in sys.argv else None))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
