#!/usr/bin/env python3
"""Deterministic resource-adaptation planner for ALPHA OS."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any


GIB = 1024 ** 3


def plan(inventory: dict[str, Any]) -> dict[str, Any]:
    cpu = inventory.get("cpu") or {}
    memory = inventory.get("memory") or {}
    devices = inventory.get("pci_devices") or []
    total = memory.get("total_bytes")
    cores = cpu.get("logical_cpus")
    arch = (inventory.get("system") or {}).get("architecture") or cpu.get("architecture") or "unknown"

    reasons: list[str] = []
    warnings: list[str] = []
    if arch not in ("x86_64", "amd64"):
        profile = "unsupported-by-this-image"
        reasons.append("La imagen actual está destinada a x86-64; se necesita un port específico para esta arquitectura.")
    elif not isinstance(total, int):
        profile = "conservative"
        reasons.append("No se pudo determinar la RAM; se selecciona el perfil conservador.")
        warnings.append("La memoria no está disponible en el inventario.")
    elif total < 2 * GIB:
        profile = "recovery-only"
        reasons.append("Menos de 2 GiB de RAM detectados; no se recomienda iniciar el escritorio completo.")
        warnings.append("Revisar requisitos antes de instalar.")
    elif total < 4 * GIB or (isinstance(cores, int) and cores <= 2):
        profile = "legacy"
        reasons.append("Recursos limitados: se priorizan bajo consumo y servicios mínimos.")
    elif total < 8 * GIB:
        profile = "standard"
        reasons.append("Recursos intermedios: escritorio estándar con servicios bajo demanda.")
    else:
        profile = "performance"
        reasons.append("Hay recursos suficientes para habilitar funciones de escritorio más completas.")

    display_devices = [d for d in devices if d.get("type") == "display"]
    missing_display_driver = any(not d.get("driver") for d in display_devices)
    if missing_display_driver:
        warnings.append("Se detectó un dispositivo gráfico PCI sin controlador asociado; usar modo gráfico conservador y ofrecer diagnóstico.")
    if not display_devices:
        warnings.append("No se identificó GPU PCI; puede tratarse de otro bus o de información incompleta.")

    if profile in ("legacy", "conservative", "recovery-only"):
        services = {"animations": False, "desktop_effects": False, "background_indexing": False, "optional_services": "on-demand"}
        desktop = "lightweight"
    elif profile == "performance":
        services = {"animations": True, "desktop_effects": "hardware-dependent", "background_indexing": "on-demand", "optional_services": "enabled-when-supported"}
        desktop = "full"
    else:
        services = {"animations": False, "desktop_effects": "hardware-dependent", "background_indexing": "on-demand", "optional_services": "on-demand"}
        desktop = "standard"

    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "engine": "alpha-compatibility-planner",
        "profile": profile,
        "desktop_mode": desktop,
        "service_policy": services,
        "detected": {"architecture": arch, "memory_bytes": total, "logical_cpus": cores, "pci_display_devices": len(display_devices)},
        "reasons": reasons,
        "warnings": warnings,
        "decision_scope": "recommendation-only",
        "limitations": [
            "No certifica compatibilidad ni garantiza que el equipo pueda arrancar.",
            "No instala controladores, cambia parámetros del kernel ni modifica particiones.",
            "No habilita aceleración gráfica sin pruebas del controlador y del dispositivo.",
            "Los umbrales son políticas iniciales y deben calibrarse con pruebas físicas."
        ]
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a non-destructive ALPHA OS resource profile from hardware inventory JSON.")
    parser.add_argument("inventory", nargs="?", help="Inventory JSON file; reads stdin when omitted.")
    args = parser.parse_args()
    try:
        raw = open(args.inventory, encoding="utf-8").read() if args.inventory else sys.stdin.read()
        result = plan(json.loads(raw))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
