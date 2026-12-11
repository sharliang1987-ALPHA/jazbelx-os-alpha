#!/usr/bin/env python3
"""Revalidate a manually selected ALPHA target without authorizing disk changes.

The caller must supply a freshly collected inventory/protection report and the
candidate review shown to the user. This module never opens block devices.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

SELECTOR = Path(__file__).with_name("alpha-target-selector.py")


class ConfirmationError(ValueError):
    """Raised when a target confirmation cannot be safely validated."""


def load_selector():
    spec = importlib.util.spec_from_file_location("alpha_target_selector_confirmation", SELECTOR)
    if spec is None or spec.loader is None:
        raise ConfirmationError("No se pudo cargar el evaluador de candidatas.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def confirm(
    fresh_inventory: dict[str, Any],
    fresh_protection: dict[str, Any],
    reviewed_selection: dict[str, Any],
    user_confirmation: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(reviewed_selection, dict) or reviewed_selection.get("phase") != "installer-target-selection-preflight":
        raise ConfirmationError("La revisión mostrada al usuario no es válida.")
    if not isinstance(user_confirmation, dict):
        raise ConfirmationError("Falta la confirmación explícita del usuario.")
    if user_confirmation.get("confirm_selected_target") is not True:
        raise ConfirmationError("El usuario no confirmó explícitamente el disco destino.")
    path = reviewed_selection.get("selected_device_path")
    identity = reviewed_selection.get("selected_persistent_identity")
    fingerprint = reviewed_selection.get("selected_identity_fingerprint")
    if not all(isinstance(value, str) and value.strip() for value in (path, identity, fingerprint)):
        raise ConfirmationError("La selección no contiene ruta, identidad persistente y huella verificables.")
    if user_confirmation.get("typed_persistent_identity") != identity:
        raise ConfirmationError("La identidad escrita no coincide exactamente con la unidad revisada.")

    current_review = load_selector().evaluate(fresh_inventory, fresh_protection)
    matches = [item for item in current_review["candidates"] if item.get("device_path") == path]
    if len(matches) != 1:
        raise ConfirmationError("La unidad seleccionada ya no existe de forma única en el inventario actualizado.")
    current = matches[0]
    if current.get("eligible_for_manual_selection") is not True:
        raise ConfirmationError("La unidad dejó de ser elegible: " + "; ".join(current.get("reasons", [])))
    if current.get("persistent_identity") != identity:
        raise ConfirmationError("La identidad persistente de la unidad cambió desde la revisión.")
    if current.get("identity_fingerprint") != fingerprint:
        raise ConfirmationError("Cambió la huella de identidad/capacidad/modelo desde la revisión; se requiere nueva revisión.")
    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "phase": "installer-target-confirmation",
        "confirmation_status": "target-confirmed-for-installation-plan-only",
        "selected_target": {
            "device_path": path,
            "persistent_identity": identity,
            "identity_fingerprint": fingerprint,
            "model": current.get("model"),
            "size_bytes": current.get("size_bytes"),
        },
        "fresh_revalidation": {
            "inventory_recomputed": True,
            "protection_recomputed": True,
            "candidate_eligibility_rechecked": True,
            "identity_and_fingerprint_match": True,
        },
        "safety": {
            "read_only": True,
            "block_devices_opened": False,
            "disk_writes": False,
            "target_selected_for_plan": True,
            "installation_authorized": False,
            "execution_allowed": False,
            "partition_changes": False,
            "filesystem_formatting": False,
            "final_destructive_confirmation_required": True,
        },
        "next_gate": "Mostrar el diseño exacto de particiones, sistemas de archivos, borrados y cambios de arranque; solicitar una confirmación destructiva separada. Esa operación aún no está implementada.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Revalida una selección manual sin modificar discos.")
    parser.add_argument("document", nargs="?", help="JSON con fresh_inventory, fresh_protection, reviewed_selection y user_confirmation; stdin si se omite.")
    args = parser.parse_args()
    try:
        raw = Path(args.document).read_text(encoding="utf-8") if args.document else sys.stdin.read()
        doc = json.loads(raw)
        result = confirm(doc.get("fresh_inventory"), doc.get("fresh_protection"),
                         doc.get("reviewed_selection"), doc.get("user_confirmation"))
    except (OSError, json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
