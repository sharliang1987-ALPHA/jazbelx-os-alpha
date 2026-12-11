#!/usr/bin/env python3
"""Validate and normalize an ALPHA OS hardware profile without applying it."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

PROFILES = {
    "unsupported-by-this-image", "conservative", "recovery-only",
    "legacy", "standard", "performance",
}
DESKTOP_MODES = {"not-supported", "lightweight", "standard", "full"}
POLICY_VALUES = {
    "animations": {"disabled", "reduced", "enabled-if-driver-verified"},
    "desktop_effects": {
        "disabled", "hardware-dependent", "disabled-until-driver-validation",
    },
    "background_indexing": {"disabled", "paused", "on-demand"},
    "optional_services": {"disabled", "on-demand", "enabled-when-supported"},
    "local_ai_models": {
        "not-assessed", "defer-until-capacity-check",
        "only-after-memory-and-accelerator-check",
    },
    "cache_budget": {"small", "moderate", "adaptive"},
    "update_schedule": {"manual-or-idle"},
    "thermal_response": {"observe-and-recommend-only"},
    "power_saving": {"respect-firmware-and-user-settings"},
}
REQUIRED_DOMAINS = {
    "cpu", "memory", "graphics", "storage", "network", "audio",
    "usb_bluetooth_input", "firmware", "thermal_power",
}


class ProfileError(ValueError):
    """Raised when a proposed hardware profile is incomplete or unsafe."""


def normalize(document: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise ProfileError("El documento raíz debe ser un objeto JSON.")
    plan = document.get("plan", document)
    if not isinstance(plan, dict):
        raise ProfileError("No se encontró un plan de hardware válido.")
    if plan.get("product") != "ALPHA OS":
        raise ProfileError("El documento no pertenece a ALPHA OS.")
    if plan.get("phase") != "installer-preflight":
        raise ProfileError("La fase del plan no corresponde a preinstalación.")
    if plan.get("decision_scope") != "recommendation-only":
        raise ProfileError("El alcance de decisión no es de solo recomendación.")
    profile = plan.get("profile")
    desktop = plan.get("desktop_mode")
    if profile not in PROFILES:
        raise ProfileError("Perfil desconocido o no permitido.")
    if desktop not in DESKTOP_MODES:
        raise ProfileError("Modo de escritorio desconocido o no permitido.")
    assessment = plan.get("hardware_assessment")
    if not isinstance(assessment, dict) or not REQUIRED_DOMAINS.issubset(assessment):
        raise ProfileError("La evaluación de hardware está incompleta.")
    for name in REQUIRED_DOMAINS:
        entry = assessment[name]
        if not isinstance(entry, dict) or not isinstance(entry.get("status"), str):
            raise ProfileError("Estado de componente inválido: " + name)
    raw_policy = plan.get("feature_policy")
    if not isinstance(raw_policy, dict):
        raise ProfileError("No existe una política de características.")
    policy: dict[str, str] = {}
    for key, allowed in POLICY_VALUES.items():
        value = raw_policy.get(key)
        if value not in allowed:
            raise ProfileError("Valor de política no permitido: " + key)
        policy[key] = value
    safety = plan.get("safety")
    if not isinstance(safety, dict) or safety.get("read_only") is not True:
        raise ProfileError("El plan no acredita el modo de inventario de solo lectura.")
    if safety.get("automatic_partitioning") is not False:
        raise ProfileError("El plan no garantiza que el particionado automático esté desactivado.")
    if safety.get("automatic_driver_installation") is not False:
        raise ProfileError("El plan no garantiza que la instalación automática de controladores esté desactivada.")

    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "profile": profile,
        "desktop_mode": desktop,
        "feature_policy": policy,
        "hardware_assessment": {
            key: {"status": assessment[key]["status"],
                  "summary": str(assessment[key].get("summary", ""))[:500]}
            for key in sorted(REQUIRED_DOMAINS)
        },
        "approval_status": "requires-explicit-user-confirmation",
        "application_status": "not-implemented",
        "execution_allowed": False,
        "safety": {
            "validation_only": True,
            "no_system_changes": True,
            "no_disk_or_partition_operations": True,
            "no_driver_or_kernel_changes": True,
            "no_security_or_thermal_protection_changes": True,
            "reversible_user_space_only": True,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate an ALPHA OS installer profile without applying it.")
    parser.add_argument("document", nargs="?", help="Exported plan JSON; reads stdin when omitted.")
    args = parser.parse_args()
    try:
        raw = open(args.document, encoding="utf-8").read() if args.document else sys.stdin.read()
        profile = normalize(json.loads(raw))
    except (OSError, json.JSONDecodeError, ProfileError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps({"valid": True, "profile": profile}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
