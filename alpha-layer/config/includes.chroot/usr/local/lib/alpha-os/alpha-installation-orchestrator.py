#!/usr/bin/env python3
"""Build a guarded, non-destructive ALPHA OS installation transaction plan.

This module deliberately does not mount, partition, format, copy files, install a
bootloader, or write to a target. It validates the hardware profile and emits a
phase-gated plan for a future installer implementation.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

CONTRACT = Path(__file__).with_name("alpha-profile-contract.py")
OS_PROTECTION = Path(__file__).with_name("alpha-existing-os-protection.py")
TARGET_SELECTOR = Path(__file__).with_name("alpha-target-selector.py")
PHASES = (
    ("hardware_preflight", "Hardware preflight", "complete"),
    ("compatibility_review", "Compatibility review", "complete"),
    ("profile_approval", "User approval of adaptation profile", "requires-user-confirmation"),
    ("existing_os_protection", "Review and protection of existing operating systems", "required-before-target-selection"),
    ("target_selection", "Target disk selection", "not-implemented"),
    ("target_confirmation", "Independent target disk confirmation", "requires-user-confirmation"),
    ("target_preparation", "Partition and filesystem preparation", "not-implemented"),
    ("system_copy", "Copy ALPHA OS root filesystem", "not-implemented"),
    ("profile_handoff", "Persist approved hardware profile", "not-implemented"),
    ("bootloader", "Install and configure bootloader", "not-implemented"),
    ("verification", "Verify installed system and boot entries", "not-implemented"),
    ("first_boot", "First boot and session adaptation", "not-implemented"),
)


class PlanError(ValueError):
    """Raised when an installation plan cannot be safely described."""


def load_contract():
    spec = importlib.util.spec_from_file_location("alpha_profile_contract", CONTRACT)
    if spec is None or spec.loader is None:
        raise PlanError("No se pudo cargar el contrato del perfil ALPHA.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_hardware_plan(document: dict[str, Any]) -> dict[str, Any]:
    try:
        return load_contract().normalize(document)
    except (ValueError, TypeError, KeyError) as exc:
        raise PlanError("El plan de hardware no supera el contrato ALPHA: " + str(exc)) from exc


def load_os_protection():
    spec = importlib.util.spec_from_file_location("alpha_existing_os_protection", OS_PROTECTION)
    if spec is None or spec.loader is None:
        raise PlanError("No se pudo cargar la barrera de protección de sistemas existentes.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_target_selector():
    spec = importlib.util.spec_from_file_location("alpha_target_selector", TARGET_SELECTOR)
    if spec is None or spec.loader is None:
        raise PlanError("No se pudo cargar el evaluador de candidatas de destino.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_transaction(
    document: dict[str, Any],
    *,
    target_device: str | None = None,
    target_inventory: dict[str, Any] | None = None,
    inspections: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    profile = validate_hardware_plan(document)
    protection = None
    protection_error = None
    target_selection_review = None
    target_selection_error = None
    if target_inventory is None:
        protection_error = "Falta el inventario de destinos; no se puede evaluar la presencia de sistemas existentes."
    else:
        try:
            protection = load_os_protection().evaluate(target_inventory, inspections or {})
            target_selection_review = load_target_selector().evaluate(target_inventory, protection)
        except (ValueError, TypeError, KeyError) as exc:
            protection_error = "No se pudo validar la protección de sistemas existentes: " + str(exc)
        except Exception as exc:
            target_selection_error = "No se pudo evaluar la elegibilidad de destino: " + str(exc)
    if target_device is not None:
        target_device = target_device.strip()
        if not target_device or len(target_device) > 256 or "\x00" in target_device:
            raise PlanError("Identificador de destino vacío o inválido.")
    if profile["profile"] == "unsupported-by-this-image":
        readiness = "blocked-unsupported-architecture"
        blockers = ["La arquitectura detectada no está soportada por esta imagen."]
    elif profile["profile"] == "recovery-only":
        readiness = "blocked-minimum-resource-profile"
        blockers = ["El dispositivo solo cumple el perfil de recuperación; no se autoriza una instalación estándar."]
    elif protection_error:
        readiness = "blocked-existing-os-protection-unavailable"
        blockers = ["La protección de sistemas existentes no pudo completarse; selección de destino bloqueada."]
    elif target_selection_error:
        readiness = "blocked-target-selection-review-unavailable"
        blockers = ["El evaluador de candidatas no pudo validar la identidad y protección de los destinos."]
    elif not protection or not protection.get("disks"):
        readiness = "blocked-no-verifiable-installation-targets"
        blockers = ["No hay unidades verificables en el inventario; no se puede avanzar a selección de destino."]
    elif any(not item.get("eligible_for_manual_selection") for item in (target_selection_review or {}).get("candidates", [])):
        readiness = "blocked-existing-os-review-required"
        blockers = ["Una o más unidades conservan bloqueos de identidad, montaje, topología o sistemas existentes/no verificados."]
    elif not (target_selection_review or {}).get("candidates"):
        readiness = "blocked-no-verifiable-installation-targets"
        blockers = ["No existen candidatas verificables para presentar al usuario."]
    else:
        readiness = "preflight-passed-installation-not-implemented"
        blockers = ["El instalador todavía no implementa selección segura de disco, particionado, copia del sistema ni bootloader."]
    steps = []
    for index, (key, label, base_status) in enumerate(PHASES, start=1):
        status = base_status
        if key in {"target_preparation", "system_copy", "profile_handoff", "bootloader", "verification", "first_boot"}:
            status = "blocked-not-implemented"
        elif key == "existing_os_protection":
            status = "review-complete-but-installation-remains-blocked" if protection else "blocked-inventory-or-inspection-missing"
        elif key == "target_selection":
            status = "candidate-review-only-not-selected" if target_selection_review else "blocked-candidate-review-unavailable"
        elif key == "target_confirmation":
            status = "requires-independent-user-confirmation"
        elif key == "profile_approval":
            status = "requires-explicit-profile-approval"
        steps.append({
            "sequence": index,
            "id": key,
            "label": label,
            "status": status,
            "destructive": key in {"target_preparation", "system_copy", "bootloader"},
            "execution": "not-implemented",
        })
    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "transaction_type": "installation",
        "plan_mode": "dry-run-only",
        "readiness": readiness,
        "profile": profile,
        "target": {
            "device_identifier": target_device,
            "selected": False,
            "confirmed": False,
            "disk_access_performed": False,
        },
        "existing_os_protection": protection,
        "existing_os_protection_error": protection_error,
        "target_selection_review": target_selection_review,
        "target_selection_error": target_selection_error,
        "steps": steps,
        "blockers": blockers + ([protection_error] if protection_error else [
            "La revisión de sistemas existentes es informativa; ningún disco queda autorizado para instalación."
        ]),
        "required_independent_confirmations": [
            "Aprobación del perfil de adaptación.",
            "Selección explícita del disco destino.",
            "Confirmación independiente del disco y de la operación destructiva.",
        ],
        "safety": {
            "dry_run": True,
            "disk_writes": False,
            "partition_changes": False,
            "filesystem_formatting": False,
            "rootfs_copy": False,
            "bootloader_changes": False,
            "driver_installation": False,
            "security_or_thermal_protections_modified": False,
            "network_or_telemetry": False,
        },
        "next_implementation_gate": "Implementar UI de selección de destino y un backend de operaciones con validación de dispositivo, doble confirmación, registro transaccional y recuperación; mantener este planificador sin privilegios.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera un plan de instalación ALPHA OS en modo dry-run.")
    parser.add_argument("document", nargs="?", help="JSON del plan de hardware; lee stdin si se omite.")
    parser.add_argument("--target-device", help="Etiqueta informativa del dispositivo; no se abre ni modifica.")
    parser.add_argument("--target-inventory", help="JSON del inventario de discos; solo se lee.")
    parser.add_argument("--inspections", help="JSON de resultados de inspección previamente obtenidos.")
    args = parser.parse_args()
    try:
        raw = Path(args.document).read_text(encoding="utf-8") if args.document else sys.stdin.read()
        target_inventory = Path(args.target_inventory).read_text(encoding="utf-8") if args.target_inventory else None
        inspections = Path(args.inspections).read_text(encoding="utf-8") if args.inspections else "{}"
        result = build_transaction(
            json.loads(raw),
            target_device=args.target_device,
            target_inventory=json.loads(target_inventory) if target_inventory else None,
            inspections=json.loads(inspections),
        )
    except (OSError, json.JSONDecodeError, PlanError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
