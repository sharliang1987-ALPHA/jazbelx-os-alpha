#!/usr/bin/env python3
"""Conservative protection gate for existing operating-system installations.

Consumes read-only target inventory and explicit inspection results. It never
opens devices, mounts filesystems, selects targets, or authorizes installation.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

IDENTIFIED = {"identified-linux", "identified-windows"}
POSSIBLE = {"possible-windows-incomplete-evidence"}


def evaluate(inventory: dict[str, Any], inspections: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(inventory, dict) or inventory.get("phase") != "installer-target-inventory":
        raise ValueError("Inventario de destinos ALPHA inválido o ausente.")
    if not isinstance(inspections, dict):
        raise ValueError("Las inspecciones deben ser un objeto indexado por punto de montaje.")

    results: list[dict[str, Any]] = []
    for disk in inventory.get("disks", []):
        if not isinstance(disk, dict) or not isinstance(disk.get("name"), str):
            continue
        findings: list[dict[str, Any]] = []
        unknown: list[str] = []
        for partition in disk.get("partitions", []):
            if not isinstance(partition, dict):
                continue
            device = partition.get("device_path", "partición desconocida")
            mounts = partition.get("mounts", [])
            if not mounts:
                unknown.append(f"{device}: partición no montada; sistema operativo no inspeccionado.")
                continue
            inspected_any = False
            for mount in mounts:
                if not isinstance(mount, dict):
                    unknown.append(f"{device}: metadatos de montaje inválidos.")
                    continue
                mountpoint = mount.get("mountpoint")
                if mount.get("read_only") is not True:
                    unknown.append(f"{device} ({mountpoint}): montaje no confirmado como solo lectura.")
                    continue
                if mount.get("mount_role") in {
                    "live-installation-media", "root-filesystem-mount",
                    "boot-partition-mount", "efi-system-partition-mount",
                }:
                    unknown.append(f"{device} ({mountpoint}): montaje del sistema activo o de arranque; excluido de inspección.")
                    continue
                result = inspections.get(mountpoint) if isinstance(mountpoint, str) else None
                if not isinstance(result, dict):
                    unknown.append(f"{device} ({mountpoint}): falta inspección explícita.")
                    continue
                inspected_any = True
                status = result.get("status")
                finding = {
                    "device_path": device,
                    "mountpoint": mountpoint,
                    "status": status if isinstance(status, str) else "unknown",
                    "operating_system": result.get("operating_system", "not-determined"),
                    "confidence": result.get("confidence", "none"),
                }
                findings.append(finding)
                if status not in IDENTIFIED | POSSIBLE | {"unrecognized"}:
                    unknown.append(f"{device} ({mountpoint}): resultado no concluyente ({status}).")
            if not inspected_any and not mounts:
                unknown.append(f"{device}: sistema operativo no determinado.")
        statuses = {item["status"] for item in findings}
        if statuses & IDENTIFIED:
            state = "existing-operating-system-detected"
        elif statuses & POSSIBLE:
            state = "possible-existing-operating-system"
        elif unknown or not findings:
            state = "operating-system-not-verified"
        else:
            state = "no-known-os-markers-in-inspected-volumes"
        results.append({
            "disk": disk.get("device_path", "/dev/" + disk["name"]),
            "state": state,
            "findings": findings,
            "unknowns": unknown,
            "installation_blocked": True,
            "requires_explicit_target_confirmation": True,
            "automatic_selection_allowed": False,
            "blank_disk_claim_allowed": False,
        })

    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "phase": "existing-os-protection-review",
        "decision_scope": "advisory-protection-only",
        "disks": results,
        "safety": {
            "read_only": True,
            "block_devices_opened": False,
            "mounts_created": False,
            "disk_writes": False,
            "installation_authorized": False,
            "automatic_selection": False,
            "absence_of_markers_means_blank_disk": False,
        },
        "limitations": [
            "La inspección solo cubre volúmenes ya montados y confirmados como solo lectura.",
            "Una partición no montada o no inspeccionada permanece desconocida; no se considera vacía.",
            "La ausencia de marcadores conocidos no demuestra que el disco esté vacío ni que no contenga otro sistema operativo.",
            "Cualquier instalación futura requiere selección explícita y confirmación independiente del disco y de la operación.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evalúa protección de sistemas existentes sin modificar discos.")
    parser.add_argument("document", nargs="?", help="JSON con inventory e inspections; usa stdin si se omite.")
    args = parser.parse_args()
    try:
        raw = open(args.document, encoding="utf-8").read() if args.document else sys.stdin.read()
        document = json.loads(raw)
        result = evaluate(document.get("inventory"), document.get("inspections", {}))
    except (OSError, json.JSONDecodeError, ValueError, AttributeError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
