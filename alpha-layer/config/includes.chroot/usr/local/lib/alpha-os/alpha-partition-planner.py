#!/usr/bin/env python3
"""Pure partition-layout preview for ALPHA OS; never reads or writes a disk."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

MIB = 1024 * 1024
GIB = 1024 * MIB
MIN_ROOT = 12 * GIB
EFI_SIZE = 512 * MIB
BIOS_GRUB_SIZE = 2 * MIB


class PartitionPlanError(ValueError):
    """Raised when a safe partition preview cannot be produced."""


def plan_layout(
    *,
    disk: dict[str, Any],
    firmware: str,
    partition_map: dict[str, Any],
    install_mode: str,
    user_acknowledgements: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(disk, dict) or disk.get("eligible_for_manual_selection") is not True:
        raise PartitionPlanError("El disco no cuenta con elegibilidad preliminar confirmada.")
    size = disk.get("size_bytes")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise PartitionPlanError("La capacidad del disco no está verificada.")
    if firmware not in {"uefi", "bios-legacy"}:
        raise PartitionPlanError("Firmware desconocido; no se puede elegir un esquema de arranque.")
    if install_mode not in {"alongside-existing-os", "verified-unallocated-space"}:
        raise PartitionPlanError("Modo de instalación no permitido por este planificador.")
    if not isinstance(partition_map, dict) or partition_map.get("verified") is not True:
        raise PartitionPlanError("Falta un mapa de particiones verificado; no se inferirá espacio libre.")
    if partition_map.get("disk_identity_fingerprint") != disk.get("identity_fingerprint"):
        raise PartitionPlanError("El mapa de particiones pertenece a otra identidad de disco o está desactualizado.")
    table = partition_map.get("table_type")
    if table not in {"gpt", "mbr"}:
        raise PartitionPlanError("Tipo de tabla de particiones desconocido.")
    if firmware == "uefi" and table != "gpt":
        raise PartitionPlanError("UEFI requiere GPT para este diseño ALPHA.")
    if firmware == "bios-legacy" and table == "gpt":
        boot_mode = "bios-on-gpt"
    else:
        boot_mode = firmware
    existing = partition_map.get("partitions")
    if not isinstance(existing, list):
        raise PartitionPlanError("La lista de particiones existentes no es válida.")
    if install_mode == "alongside-existing-os":
        if not existing:
            raise PartitionPlanError("No hay una instalación existente identificada para el modo junto a otro sistema.")
        if not any(item.get("operating_system") in {"identified-windows", "identified-linux"} for item in existing if isinstance(item, dict)):
            raise PartitionPlanError("No existe evidencia suficiente de un sistema operativo que deba conservarse.")
    free_extents = partition_map.get("verified_free_extents")
    if not isinstance(free_extents, list) or not free_extents:
        raise PartitionPlanError("No hay regiones libres verificadas; ALPHA no calculará espacio por diferencia.")
    normalized = []
    for extent in free_extents:
        if not isinstance(extent, dict):
            raise PartitionPlanError("Región libre inválida.")
        start = extent.get("start_bytes")
        length = extent.get("length_bytes")
        if (not isinstance(start, int) or isinstance(start, bool) or start < 0
                or not isinstance(length, int) or isinstance(length, bool) or length <= 0):
            raise PartitionPlanError("Límites de región libre inválidos.")
        if start + length > size:
            raise PartitionPlanError("Una región libre excede la capacidad del disco.")
        normalized.append((start, length))
    normalized.sort()
    for index in range(1, len(normalized)):
        if normalized[index][0] < normalized[index - 1][0] + normalized[index - 1][1]:
            raise PartitionPlanError("Las regiones libres se superponen.")
    occupied = []
    for partition in existing:
        if not isinstance(partition, dict):
            raise PartitionPlanError("Entrada de partición existente inválida.")
        start = partition.get("start_bytes")
        length = partition.get("size_bytes")
        if not isinstance(start, int) or isinstance(start, bool) or start < 0 or not isinstance(length, int) or isinstance(length, bool) or length <= 0 or start + length > size:
            raise PartitionPlanError("Los límites de una partición existente no están verificados.")
        occupied.append((start, start + length))
    for free_start, free_length in normalized:
        free_end = free_start + free_length
        if any(free_start < occupied_end and occupied_start < free_end for occupied_start, occupied_end in occupied):
            raise PartitionPlanError("Una región declarada libre se superpone con una partición existente.")
    largest = max(normalized, key=lambda item: item[1])
    required_root = max(MIN_ROOT, min(size // 2, 40 * GIB))
    needs_efi = firmware == "uefi" and not any(
        isinstance(item, dict) and item.get("role") == "efi-system-partition"
        and item.get("verified") is True and item.get("reusable") is True
        for item in existing
    )
    needs_bios_grub = firmware == "bios-legacy" and table == "gpt"
    required = required_root + (EFI_SIZE if needs_efi else 0) + (BIOS_GRUB_SIZE if needs_bios_grub else 0)
    if largest[1] < required:
        raise PartitionPlanError(
            f"Espacio libre contiguo insuficiente: se requieren {required} bytes y la mayor región tiene {largest[1]}."
        )
    if firmware == "uefi" and table != "gpt":
        raise PartitionPlanError("No se permite crear una partición EFI sobre una tabla MBR en este flujo.")
    segments = []
    cursor = largest[0]
    if needs_bios_grub:
        segments.append({
            "role": "bios-boot", "start_bytes": cursor,
            "size_bytes": BIOS_GRUB_SIZE, "filesystem": None,
            "mountpoint": None, "format_required": False,
        })
        cursor += BIOS_GRUB_SIZE
    if needs_efi:
        segments.append({
            "role": "efi-system-partition", "start_bytes": cursor,
            "size_bytes": EFI_SIZE, "filesystem": "FAT32",
            "mountpoint": "/boot/efi", "format_required": True,
        })
        cursor += EFI_SIZE
    segments.append({
        "role": "alpha-root", "start_bytes": cursor,
        "size_bytes": largest[1] - (EFI_SIZE if needs_efi else 0),
        "filesystem": "ext4", "mountpoint": "/",
        "format_required": True,
    })
    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "phase": "partition-layout-preview",
        "status": "preview-requires-independent-destructive-confirmation",
        "disk": {
            "device_path": disk.get("device_path"),
            "identity_fingerprint": disk.get("identity_fingerprint"),
            "size_bytes": size,
        },
        "firmware": firmware,
        "boot_mode": boot_mode,
        "partition_table": table,
        "install_mode": install_mode,
        "preservation_policy": {
            "existing_partitions_modified": False,
            "existing_partitions_deleted": False,
            "existing_os_data_preserved_by_plan": True,
            "only_verified_free_extent_used": True,
        },
        "proposed_partitions": segments,
        "safety": {
            "preview_only": True,
            "block_devices_opened": False,
            "disk_writes": False,
            "partition_changes": False,
            "formatting": False,
            "installation_authorized": False,
            "execution_allowed": False,
            "final_destructive_confirmation_required": True,
        },
        "limitations": [
            "El mapa y las regiones libres deben proceder de un lector de particiones independiente, probado y de solo lectura.",
            "Este componente no detecta ni calcula espacio libre, no mueve/redimensiona particiones y no modifica el disco.",
            "La partición raíz usa ext4; no se crea partición swap, se reserva swapfile para una fase posterior.",
            "En BIOS sobre GPT se reserva una partición BIOS Boot de 2 MiB; su compatibilidad final debe validarse con GRUB y firmware reales.",
            "El esquema final debe validarse con firmware y cargador de arranque reales antes de implementar escritura.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Previsualiza particiones ALPHA sin acceder a discos.")
    parser.add_argument("document", nargs="?", help="JSON de entrada; stdin si se omite.")
    args = parser.parse_args()
    try:
        raw = open(args.document, encoding="utf-8").read() if args.document else sys.stdin.read()
        doc = json.loads(raw)
        result = plan_layout(
            disk=doc.get("disk"), firmware=doc.get("firmware"),
            partition_map=doc.get("partition_map"), install_mode=doc.get("install_mode"),
            user_acknowledgements=doc.get("user_acknowledgements"),
        )
    except (OSError, json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
