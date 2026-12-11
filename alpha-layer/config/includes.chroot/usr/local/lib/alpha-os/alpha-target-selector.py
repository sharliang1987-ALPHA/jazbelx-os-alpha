#!/usr/bin/env python3
"""Pure, read-only target eligibility evaluator for ALPHA OS.

This component never opens devices or performs installation operations. It
cross-checks inventory identity with the existing-OS protection report and
returns candidates that still require independent human selection/confirmation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from typing import Any

INVENTORY_PHASE = "installer-target-inventory"
SAFE_OS_STATE = "no-known-os-markers-in-inspected-volumes"


class SelectionError(ValueError):
    """Raised when inventory/protection inputs cannot be safely evaluated."""


def _identity(disk: dict[str, Any]) -> str | None:
    aliases = disk.get("stable_ids")
    if not isinstance(aliases, list) or not aliases:
        return None
    clean = sorted({item.strip() for item in aliases if isinstance(item, str) and item.strip()})
    return clean[0] if len(clean) == 1 else None


def _fingerprint(disk: dict[str, Any], identity: str) -> str:
    payload = {
        "identity": identity,
        "serial": disk.get("serial"),
        "size_bytes": disk.get("size_bytes"),
        "model": disk.get("model"),
        "vendor": disk.get("vendor"),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def evaluate(inventory: dict[str, Any], protection: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(inventory, dict) or inventory.get("phase") != INVENTORY_PHASE:
        raise SelectionError("Inventario de destinos inválido.")
    if not isinstance(protection, dict) or not isinstance(protection.get("disks"), list):
        raise SelectionError("Falta un informe válido de protección de sistemas existentes.")
    if protection.get("safety", {}).get("installation_authorized") is not False:
        raise SelectionError("El informe de protección no conserva el bloqueo de instalación.")

    protection_by_disk = {
        item.get("disk"): item for item in protection["disks"]
        if isinstance(item, dict) and isinstance(item.get("disk"), str)
    }
    inventory_disks = inventory.get("disks")
    if not isinstance(inventory_disks, list):
        raise SelectionError("La lista de discos del inventario no es válida.")

    identity_counts: dict[str, int] = {}
    for disk in inventory_disks:
        if isinstance(disk, dict):
            identity = _identity(disk)
            if identity:
                identity_counts[identity] = identity_counts.get(identity, 0) + 1

    results: list[dict[str, Any]] = []
    for disk in inventory_disks:
        if not isinstance(disk, dict) or not isinstance(disk.get("device_path"), str):
            continue
        reasons: list[str] = []
        identity = _identity(disk)
        if not identity:
            reasons.append("Identidad persistente ausente, ambigua o múltiple.")
        elif identity_counts.get(identity) != 1:
            reasons.append("La identidad persistente aparece duplicada en el inventario.")
        if disk.get("selectable") is not True:
            reasons.extend(str(reason) for reason in disk.get("blocked_reasons", []))
            if not disk.get("blocked_reasons"):
                reasons.append("El inventario no considera elegible esta unidad.")
        if disk.get("is_live_media") is not False:
            reasons.append("No se ha demostrado que esta unidad sea distinta del medio Live.")
        if disk.get("mounted") is not False:
            reasons.append("La unidad contiene montajes activos o el estado no está verificado.")
        if disk.get("swap_active") is not False:
            reasons.append("La unidad contiene swap activo o el estado no está verificado.")
        if disk.get("read_only") is not False:
            reasons.append("La unidad está marcada como solo lectura o el estado no está verificado.")
        size = disk.get("size_bytes")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            reasons.append("Capacidad ausente o inválida.")
        topology = disk.get("topology")
        if not isinstance(topology, dict) or topology.get("holders") != [] or topology.get("slaves") != []:
            reasons.append("Topología compuesta no descartada.")
        partitions = disk.get("partitions")
        if not isinstance(partitions, list):
            reasons.append("No se pudo enumerar el contenido de particiones.")
            partitions = []
        for partition in partitions:
            if not isinstance(partition, dict):
                reasons.append("Entrada de partición inválida.")
                continue
            if partition.get("mounted") is not False or partition.get("swap_active") is not False:
                reasons.append(str(partition.get("device_path", "Partición")) + ": montaje o swap activo/no verificado.")
        protection_entry = protection_by_disk.get(disk["device_path"])
        if not protection_entry:
            reasons.append("No existe evaluación de protección asociada a esta unidad.")
        elif protection_entry.get("installation_blocked") is not True:
            reasons.append("La barrera no mantiene bloqueada la instalación.")
        elif protection_entry.get("state") != SAFE_OS_STATE:
            reasons.append("Sistemas existentes o particiones no verificadas: " + str(protection_entry.get("state")))
        elif protection_entry.get("unknowns"):
            reasons.append("Persisten particiones o volúmenes desconocidos.")
        # Even a clean review is only a candidate: user selection and confirmation remain separate.
        results.append({
            "device_path": disk["device_path"],
            "model": disk.get("model"),
            "size_bytes": size,
            "persistent_identity": identity,
            "identity_fingerprint": _fingerprint(disk, identity) if identity else None,
            "status": "candidate-requires-independent-confirmation" if not reasons else "blocked",
            "eligible_for_manual_selection": not reasons,
            "reasons": sorted(set(reasons)),
            "automatic_selection_allowed": False,
            "installation_authorized": False,
        })

    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "phase": "installer-target-selection-preflight",
        "decision_scope": "read-only-candidate-evaluation",
        "candidates": results,
        "safety": {
            "read_only": True,
            "block_devices_opened": False,
            "disk_writes": False,
            "automatic_selection": False,
            "installation_authorized": False,
            "independent_user_confirmation_required": True,
        },
        "limitations": [
            "Una candidata no es una selección ni una autorización de instalación.",
            "La identidad se vuelve a verificar obligatoriamente justo antes de cualquier operación futura.",
            "No se inspeccionan tablas de particiones, firmas, cifrado, salud SMART ni contenido adicional.",
            "La ausencia de marcadores conocidos no demuestra que una unidad esté vacía.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evalúa candidatas de destino ALPHA sin modificar unidades.")
    parser.add_argument("document", nargs="?", help="JSON con inventory y protection; stdin si se omite.")
    args = parser.parse_args()
    try:
        raw = open(args.document, encoding="utf-8").read() if args.document else sys.stdin.read()
        document = json.loads(raw)
        result = evaluate(document.get("inventory"), document.get("protection"))
    except (OSError, json.JSONDecodeError, ValueError, AttributeError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
