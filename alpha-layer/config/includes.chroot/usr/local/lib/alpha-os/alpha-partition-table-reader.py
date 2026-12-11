#!/usr/bin/env python3
"""Read-only partition table reader using util-linux sfdisk JSON output.

No partitioning command is invoked. The caller must explicitly confirm the
requested device path; identity is checked against a fresh sysfs inventory.
"""
from __future__ import annotations

import argparse
import json
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SFDISK_CANDIDATES = ("/usr/sbin/sfdisk", "/sbin/sfdisk", "/usr/bin/sfdisk")
DEVICE_RE = re.compile(r"^/dev/(?:sd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")


class PartitionTableError(ValueError):
    pass


def _positive_int(value: Any, label: str, allow_zero: bool = False) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < (0 if allow_zero else 1):
        raise PartitionTableError(f"Valor {label} no válido en la tabla.")
    return value


def _valid_partition_node(device_path: str, part_path: Any) -> bool:
    if not isinstance(part_path, str):
        return False
    suffix = part_path[len(device_path):] if part_path.startswith(device_path) else ""
    if device_path.startswith("/dev/nvme") or device_path.startswith("/dev/mmcblk"):
        return bool(re.fullmatch(r"p[1-9][0-9]*", suffix))
    return bool(re.fullmatch(r"[1-9][0-9]*", suffix))

def parse_sfdisk_document(
    document: dict[str, Any],
    *,
    device_path: str,
    identity_fingerprint: str,
    disk_size_bytes: int,
) -> dict[str, Any]:
    partition_table = document.get("partitiontable") if isinstance(document, dict) else None
    if not isinstance(partition_table, dict):
        raise PartitionTableError("La salida no contiene partitiontable JSON.")
    label = partition_table.get("label")
    if label not in {"gpt", "dos"}:
        raise PartitionTableError("Solo se admiten tablas GPT o MBR/DOS identificadas.")
    sector_size = _positive_int(partition_table.get("sectorsize", 512), "sectorsize")
    total_sectors = _positive_int(partition_table.get("sectors", disk_size_bytes // sector_size), "sectors")
    if total_sectors * sector_size > disk_size_bytes:
        raise PartitionTableError("La geometría de la tabla excede la capacidad del disco.")
    raw_parts = partition_table.get("partitions", [])
    if not isinstance(raw_parts, list):
        raise PartitionTableError("La lista de particiones no es válida.")
    partitions = []
    occupied = []
    for raw in raw_parts:
        if not isinstance(raw, dict):
            raise PartitionTableError("Registro de partición inválido.")
        start = _positive_int(raw.get("start"), "start", allow_zero=True)
        sectors = _positive_int(raw.get("size"), "size")
        end = start + sectors
        if end > total_sectors:
            raise PartitionTableError("Una partición excede los límites del disco.")
        if any(start < old_end and old_start < end for old_start, old_end in occupied):
            raise PartitionTableError("La tabla contiene particiones superpuestas.")
        occupied.append((start, end))
        part_path = raw.get("node")
        if not _valid_partition_node(device_path, part_path):
            raise PartitionTableError("La ruta de una partición no corresponde exactamente al disco solicitado.")
        ptype = raw.get("type")
        if label == "dos" and isinstance(ptype, str):
            mbr_type = ptype.lower().removeprefix("0x").zfill(2)
            if mbr_type in {"05", "0f", "85"}:
                raise PartitionTableError("MBR contiene una partición extendida; el lector aún no interpreta de forma segura su contenedor y particiones lógicas.")
        name = raw.get("name")
        role = "unknown"
        if label == "gpt" and isinstance(ptype, str):
            normalized = ptype.lower()
            if normalized == "c12a7328-f81f-11d2-ba4b-00a0c93ec93b":
                role = "efi-system-partition"
            elif normalized == "21686148-6449-6e6f-744e-656564454649":
                role = "bios-boot"
            elif normalized == "e3c9e316-0b5c-4db8-817d-f92df00215ae":
                role = "microsoft-reserved"
            elif normalized == "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7":
                role = "microsoft-basic-data"
            elif normalized == "0fc63daf-8483-4772-8e79-3d69d8477de4":
                role = "linux-filesystem"
        elif label == "dos" and isinstance(ptype, str):
            role = "mbr-type-" + ptype.lower()
        partitions.append({
            "device_path": part_path,
            "start_bytes": start * sector_size,
            "size_bytes": sectors * sector_size,
            "type": ptype,
            "name": name,
            "role": role,
            "operating_system": "not-determined",
            "verified": True,
            "reusable": False,
        })
    occupied.sort()
    if label == "gpt" and ("firstlba" not in partition_table or "lastlba" not in partition_table):
        raise PartitionTableError("GPT no informa sus límites utilizables; se rechaza inferir espacio libre.")
    first_usable = _positive_int(partition_table.get("firstlba", 1), "firstlba", allow_zero=True)
    last_usable = _positive_int(partition_table.get("lastlba", total_sectors - 1), "lastlba", allow_zero=True)
    if first_usable > last_usable or last_usable >= total_sectors:
        raise PartitionTableError("Límites utilizables de la tabla no válidos.")
    free = []
    cursor = first_usable
    for start, end in occupied:
        if end <= first_usable or start > last_usable:
            continue
        clipped_start, clipped_end = max(start, first_usable), min(end, last_usable + 1)
        if clipped_start > cursor:
            free.append({"start_bytes": cursor * sector_size, "length_bytes": (clipped_start - cursor) * sector_size})
        cursor = max(cursor, clipped_end)
    if cursor <= last_usable:
        free.append({"start_bytes": cursor * sector_size, "length_bytes": (last_usable + 1 - cursor) * sector_size})
    return {
        "schema_version": 1,
        "phase": "read-only-partition-table-map",
        "device_path": device_path,
        "disk_identity_fingerprint": identity_fingerprint,
        "verified": True,
        "table_type": "gpt" if label == "gpt" else "mbr",
        "sector_size": sector_size,
        "disk_size_bytes": disk_size_bytes,
        "partitions": partitions,
        "verified_free_extents": free,
        "safety": {
            "read_only": True, "block_device_opened_by_reader": False,
            "partition_table_written": False, "disk_writes": False,
            "partition_changes": False, "formatting": False,
        },
        "limitations": [
            "Los tipos de partición no identifican por sí solos un sistema operativo ni el contenido del volumen.",
            "Las regiones libres se calculan dentro de los límites utilizables informados por sfdisk; requieren contraste físico y revalidación antes de cualquier operación.",
            "La reutilización de una ESP requiere inspección independiente de solo lectura y validación del cargador; este lector nunca la marca reutilizable.",
        ],
    }


def read_partition_table(
    *,
    device_path: str,
    identity_fingerprint: str,
    disk_size_bytes: int,
    confirmed_device_path: str,
    inventory: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(device_path, str) or not DEVICE_RE.fullmatch(device_path):
        raise PartitionTableError("Ruta de dispositivo no admitida.")
    if confirmed_device_path != device_path:
        raise PartitionTableError("La ruta del dispositivo no fue confirmada explícitamente.")
    if not isinstance(identity_fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", identity_fingerprint):
        raise PartitionTableError("Huella de identidad no válida.")
    if not isinstance(inventory, dict) or inventory.get("phase") != "installer-target-inventory":
        raise PartitionTableError("Falta inventario de destinos actualizado.")
    matches = [d for d in inventory.get("disks", []) if isinstance(d, dict) and d.get("device_path") == device_path]
    if len(matches) != 1:
        raise PartitionTableError("El dispositivo no aparece exactamente una vez en el inventario.")
    disk = matches[0]
    if disk.get("selectable") is not True or disk.get("mounted") is not False or disk.get("swap_active") is not False or disk.get("read_only") is not False:
        raise PartitionTableError("El inventario no considera seguro inspeccionar este destino.")
    if disk.get("size_bytes") != disk_size_bytes:
        raise PartitionTableError("La capacidad no coincide con el inventario actualizado.")
    aliases = disk.get("stable_ids")
    if not isinstance(aliases, list) or not aliases:
        raise PartitionTableError("Falta identidad persistente del dispositivo.")
    identity = sorted({item.strip() for item in aliases if isinstance(item, str) and item.strip()})
    if not identity:
        raise PartitionTableError("Identidad persistente vacía o inválida.")
    payload = {
        "identity": identity[0], "serial": disk.get("serial"),
        "size_bytes": disk.get("size_bytes"), "model": disk.get("model"),
        "vendor": disk.get("vendor"),
    }
    expected_fingerprint = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if identity_fingerprint != expected_fingerprint:
        raise PartitionTableError("La huella no coincide con la identidad del inventario actualizado.")
    binary = next((candidate for candidate in SFDISK_CANDIDATES if os.path.isfile(candidate) and os.access(candidate, os.X_OK)), None)
    if binary is None:
        binary = shutil.which("sfdisk")
    if not binary:
        raise PartitionTableError("No está disponible sfdisk de util-linux; no se instalará automáticamente.")
    completed = subprocess.run(
        [binary, "--json", device_path],
        check=False, capture_output=True, text=True, timeout=15,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
    )
    if completed.returncode != 0:
        raise PartitionTableError("sfdisk no pudo leer la tabla: " + (completed.stderr.strip()[:300] or "error sin detalle"))
    try:
        document = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise PartitionTableError("sfdisk devolvió JSON inválido.") from exc
    result = parse_sfdisk_document(document, device_path=device_path,
                                   identity_fingerprint=identity_fingerprint,
                                   disk_size_bytes=disk_size_bytes)
    result["safety"]["block_device_opened_by_reader"] = True
    result["safety"]["opened_read_only_via_sfdisk"] = True
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Lee GPT/MBR mediante sfdisk en modo JSON, sin escribir.")
    parser.add_argument("--device", required=True)
    parser.add_argument("--identity-fingerprint", required=True)
    parser.add_argument("--disk-size-bytes", required=True, type=int)
    parser.add_argument("--confirm-device", required=True, help="Debe coincidir exactamente con --device.")
    parser.add_argument("--inventory-json", required=True, help="Inventario actualizado generado por ALPHA.")
    args = parser.parse_args()
    try:
        inventory = json.loads(Path(args.inventory_json).read_text(encoding="utf-8"))
        result = read_partition_table(
            device_path=args.device, identity_fingerprint=args.identity_fingerprint,
            disk_size_bytes=args.disk_size_bytes, confirmed_device_path=args.confirm_device,
            inventory=inventory,
        )
    except (OSError, json.JSONDecodeError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
