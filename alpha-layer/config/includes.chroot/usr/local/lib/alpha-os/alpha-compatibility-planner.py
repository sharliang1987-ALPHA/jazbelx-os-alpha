#!/usr/bin/env python3
"""Deterministic, non-destructive installer adaptation planner for ALPHA OS."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

GIB = 1024 ** 3


def _list(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _status(value: Any) -> str:
    return "detected" if value is not None else "requires-verification"


def plan(inventory: dict[str, Any]) -> dict[str, Any]:
    cpu = inventory.get("cpu") or {}
    memory = inventory.get("memory") or {}
    firmware = inventory.get("firmware") or {}
    devices = _list(inventory.get("pci_devices"))
    storage = _list(inventory.get("storage"))
    network = _list(inventory.get("network"))
    peripherals = inventory.get("peripherals") or {}
    thermal_power = inventory.get("thermal_power") or {}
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

    displays = [d for d in devices if d.get("type") == "display"]
    audio = [d for d in devices if d.get("type") == "multimedia"]
    networks = [d for d in devices if d.get("type") == "network"]
    storage_controllers = [d for d in devices if d.get("type") == "storage_controller"]
    unbound_display = any(not d.get("driver") for d in displays)
    if unbound_display:
        warnings.append("Hay GPU PCI sin controlador asociado; aceleración gráfica no verificada.")
    if not displays:
        warnings.append("No se identificó GPU PCI; puede existir otro bus gráfico o faltar información.")
    if not storage:
        warnings.append("No se detectaron unidades de almacenamiento; comprobar controladores y medios antes de instalar.")
    if not network and not networks:
        warnings.append("No se detectó conectividad; la instalación debe poder continuar sin red.")
    if firmware.get("secure_boot_status") != "verified":
        warnings.append("Secure Boot no está verificado; no se presupone compatibilidad con arranque seguro.")

    low_resource = profile in ("legacy", "conservative", "recovery-only")
    if profile == "unsupported-by-this-image":
        desktop = "not-supported"
        policy = {
            "animations": "disabled", "desktop_effects": "disabled",
            "background_indexing": "disabled", "optional_services": "disabled",
            "local_ai_models": "not-assessed"
        }
    elif low_resource:
        desktop = "lightweight"
        policy = {
            "animations": "disabled", "desktop_effects": "disabled",
            "background_indexing": "paused", "optional_services": "on-demand",
            "local_ai_models": "defer-until-capacity-check"
        }
    elif profile == "performance":
        desktop = "full"
        policy = {
            "animations": "enabled-if-driver-verified", "desktop_effects": "hardware-dependent",
            "background_indexing": "on-demand", "optional_services": "enabled-when-supported",
            "local_ai_models": "only-after-memory-and-accelerator-check"
        }
    else:
        desktop = "standard"
        policy = {
            "animations": "reduced", "desktop_effects": "hardware-dependent",
            "background_indexing": "on-demand", "optional_services": "on-demand",
            "local_ai_models": "defer-until-capacity-check"
        }

    if unbound_display:
        policy["desktop_effects"] = "disabled-until-driver-validation"
        policy["animations"] = "disabled"
    policy.update({
        "cache_budget": "small" if low_resource else "moderate" if profile == "standard" else "adaptive",
        "update_schedule": "manual-or-idle",
        "thermal_response": "observe-and-recommend-only",
        "power_saving": "respect-firmware-and-user-settings"
    })

    def domain(status: str, summary: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"status": status, "summary": summary, "details": details or {}}

    cpu_status = "detected" if cpu.get("model") or cores else "requires-verification"
    ram_status = "detected" if isinstance(total, int) else "requires-verification"
    gpu_status = "requires-verification" if not displays or unbound_display else "detected-device-driver-bound"
    audio_status = "detected" if audio or peripherals.get("sound") else "requires-verification"
    net_status = "detected" if network or networks else "requires-verification"
    thermal_status = "detected" if thermal_power.get("thermal_zones") else "requires-verification"
    firmware_status = "detected" if firmware.get("boot_mode") else "requires-verification"

    domains = {
        "cpu": domain(cpu_status, "Procesador inventariado; capacidad evaluada por arquitectura y núcleos disponibles.",
                      {"model": cpu.get("model"), "logical_cpus": cores, "supports_64bit": cpu.get("supports_64bit")}),
        "memory": domain(ram_status, "RAM evaluada para seleccionar el perfil de consumo.",
                         {"total_bytes": total, "available_bytes": memory.get("available_bytes"), "swap_total_bytes": memory.get("swap_total_bytes")}),
        "graphics": domain(gpu_status, "La presencia de un dispositivo/controlador no certifica aceleración ni resolución.",
                          {"pci_devices": len(displays), "unbound_devices": sum(1 for d in displays if not d.get("driver")), "drm_connectors": len(_list(peripherals.get("drm")))}),
        "storage": domain("detected" if storage else "requires-verification", "Unidades listadas; salud, particiones y compatibilidad de instalación no se prueban.",
                          {"devices": len(storage), "controllers": len(storage_controllers)}),
        "network": domain(net_status, "Interfaces detectadas; conectividad real y firmware requieren prueba.",
                          {"interfaces": len(network), "pci_controllers": len(networks)}),
        "audio": domain(audio_status, "Dispositivos de audio inventariados; reproducción requiere prueba funcional.",
                        {"pci_devices": len(audio), "sound_nodes": len(_list(peripherals.get("sound")))}),
        "usb_bluetooth_input": domain("detected" if any(peripherals.get(k) for k in ("usb", "bluetooth", "input")) else "requires-verification",
                                      "Periféricos enumerados cuando el kernel los expone.",
                                      {k: len(_list(peripherals.get(k))) for k in ("usb", "bluetooth", "input")}),
        "firmware": domain(firmware_status, "Modo de arranque observado; Secure Boot queda pendiente de verificación.",
                           {"boot_mode": firmware.get("boot_mode"), "secure_boot_status": firmware.get("secure_boot_status")}),
        "thermal_power": domain(thermal_status, "Sensores y fuentes de energía observados; ausencia de sensor no significa temperatura segura.",
                               {"thermal_zones": len(_list(thermal_power.get("thermal_zones"))), "power_supplies": len(_list(thermal_power.get("power_supplies")))}),
    }

    return {
        "schema_version": 2,
        "product": "ALPHA OS",
        "engine": "alpha-compatibility-planner",
        "phase": "installer-preflight",
        "profile": profile,
        "desktop_mode": desktop,
        "feature_policy": policy,
        "hardware_assessment": domains,
        "detected": {"architecture": arch, "memory_bytes": total, "logical_cpus": cores,
                     "pci_display_devices": len(displays), "storage_devices": len(storage)},
        "reasons": reasons,
        "warnings": warnings,
        "decision_scope": "recommendation-only",
        "safety": {
            "read_only": True, "automatic_driver_installation": False,
            "automatic_partitioning": False, "disk_writes_before_confirmation": False,
            "disable_security_or_thermal_protections": False, "user_confirmation_required_for_install": True
        },
        "limitations": [
            "No certifica compatibilidad ni garantiza que el equipo pueda arrancar.",
            "Un controlador asociado no demuestra que el dispositivo funcione correctamente.",
            "No instala controladores, cambia parámetros del kernel ni modifica particiones.",
            "No habilita aceleración gráfica sin pruebas funcionales.",
            "Los umbrales son políticas iniciales y deben calibrarse con pruebas físicas."
        ]
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a non-destructive ALPHA OS installer adaptation plan from hardware inventory JSON.")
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
