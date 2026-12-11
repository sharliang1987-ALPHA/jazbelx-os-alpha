#!/usr/bin/env python3
"""Read-only runtime resource observer and policy recommender for ALPHA OS.

This first release observes live pressure and recommends reversible user-space
modes. It never changes services, kernel settings, drivers, power settings,
or files. No telemetry is transmitted.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("ALPHA_SYSFS_ROOT", "/"))
GIB = 1024 ** 3


def read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def rooted(path: str) -> Path:
    return ROOT / path.lstrip("/")


def memory_sample() -> dict[str, int | None]:
    values: dict[str, int] = {}
    for line in read_text(rooted("/proc/meminfo")).splitlines():
        match = re.match(r"^(MemTotal|MemAvailable|SwapTotal|SwapFree):\s+(\d+)", line)
        if match:
            values[match.group(1)] = int(match.group(2)) * 1024
    total, available = values.get("MemTotal"), values.get("MemAvailable")
    return {
        "total_bytes": total,
        "available_bytes": available,
        "used_percent": round((1 - available / total) * 100, 1) if total and available is not None else None,
        "swap_total_bytes": values.get("SwapTotal"),
        "swap_free_bytes": values.get("SwapFree"),
    }


def cpu_sample() -> dict[str, Any]:
    line = read_text(rooted("/proc/loadavg")).split()
    try:
        load_1m = float(line[0])
    except (ValueError, IndexError):
        load_1m = None
    cores = os.cpu_count()
    return {
        "load_1m": load_1m,
        "logical_cpus": cores,
        "load_per_cpu": round(load_1m / cores, 2) if load_1m is not None and cores else None,
    }


def thermal_sample() -> dict[str, Any]:
    readings: list[float] = []
    base = rooted("/sys/class/thermal")
    if base.is_dir():
        for zone in sorted(base.glob("thermal_zone*")):
            raw = read_text(zone / "temp")
            try:
                value = float(raw)
                # Linux thermal sysfs convention is usually millidegrees C.
                celsius = value / 1000 if value > 1000 else value
                if -20 <= celsius <= 150:
                    readings.append(round(celsius, 1))
            except ValueError:
                continue
    return {"temperatures_c": readings, "max_c": max(readings) if readings else None}


def power_sample() -> dict[str, Any]:
    states: list[str] = []
    percentages: list[float] = []
    base = rooted("/sys/class/power_supply")
    if base.is_dir():
        for supply in sorted(base.iterdir()):
            kind = read_text(supply / "type").lower()
            if kind == "battery":
                status = read_text(supply / "status").lower()
                capacity = read_text(supply / "capacity")
                if status:
                    states.append(status)
                try:
                    percentages.append(float(capacity))
                except ValueError:
                    pass
    return {
        "battery_present": bool(states or percentages),
        "battery_status": states[0] if states else "unknown",
        "battery_percent": min(percentages) if percentages else None,
    }


def observe() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "observer": "alpha-resource-manager",
        "observed_at_unix": int(time.time()),
        "collection": {"mode": "read-only", "network": False, "privileged_access_required": False},
        "cpu": cpu_sample(),
        "memory": memory_sample(),
        "thermal": thermal_sample(),
        "power": power_sample(),
    }


def recommend(sample: dict[str, Any]) -> dict[str, Any]:
    cpu = sample.get("cpu") or {}
    mem = sample.get("memory") or {}
    thermal = sample.get("thermal") or {}
    power = sample.get("power") or {}
    load = cpu.get("load_per_cpu")
    used = mem.get("used_percent")
    temp = thermal.get("max_c")
    battery = power.get("battery_percent")
    status = str(power.get("battery_status", "unknown")).lower()

    signals: list[str] = []
    known_metrics = sum(isinstance(value, (int, float)) for value in (used, load, temp))
    if isinstance(used, (int, float)) and used >= 90:
        signals.append("memory-critical")
    elif isinstance(used, (int, float)) and used >= 80:
        signals.append("memory-high")
    if isinstance(load, (int, float)) and load >= 1.5:
        signals.append("cpu-high")
    if isinstance(temp, (int, float)) and temp >= 85:
        signals.append("thermal-critical")
    elif isinstance(temp, (int, float)) and temp >= 75:
        signals.append("thermal-high")
    if isinstance(battery, (int, float)) and battery <= 20 and status != "charging":
        signals.append("battery-low")

    if "thermal-critical" in signals or "memory-critical" in signals:
        mode = "eco"
        rationale = "Presión crítica detectada; reducir trabajo opcional y priorizar estabilidad."
    elif signals:
        mode = "balanced"
        rationale = "Presión moderada detectada; posponer tareas no esenciales."
    elif known_metrics < 2:
        mode = "balanced"
        signals.append("insufficient-metrics")
        rationale = "Datos insuficientes; se evita recomendar el modo de máximo rendimiento."
    else:
        mode = "performance"
        rationale = "No se detecta presión significativa en las métricas disponibles."

    actions = {
        "eco": ["pausar_indexacion_opcional", "reducir_animaciones", "posponer_tareas_en_segundo_plano"],
        "balanced": ["limitar_tareas_en_segundo_plano", "mantener_efectos_visuales_basicos"],
        "performance": ["permitir_tareas_bajo_demanda", "mantener_interfaz_completa"],
    }[mode]
    return {
        "schema_version": 1,
        "product": "ALPHA OS",
        "engine": "alpha-resource-manager",
        "mode": mode,
        "signals": signals,
        "rationale": rationale,
        "recommended_user_space_actions": actions,
        "execution": "recommendation-only",
        "safety": {
            "changes_applied": False,
            "security_services_untouched": True,
            "kernel_drivers_power_and_partitions_untouched": True,
            "automatic_service_stopping": False,
        },
        "limitations": [
            "Una lectura aislada no establece tendencias ni sustituye un monitor continuo.",
            "Las temperaturas dependen de los sensores expuestos por el firmware y el kernel.",
            "La recomendación no representa una medición certificada de rendimiento."
        ],
    }


def watch(interval: float, stop_after: int | None = None):
    """Emit observations and debounced mode transitions without changing the system."""
    if interval < 2:
        raise ValueError("El intervalo mínimo de monitorización es de 2 segundos.")
    current_mode = None
    candidate_mode = None
    candidate_count = 0
    count = 0
    while stop_after is None or count < stop_after:
        sample = observe()
        recommendation = recommend(sample)
        desired = recommendation["mode"]
        if desired == current_mode:
            candidate_mode, candidate_count = None, 0
        elif desired == candidate_mode:
            candidate_count += 1
        else:
            candidate_mode, candidate_count = desired, 1
        transition = None
        if candidate_count >= 2 or (current_mode is None and candidate_count >= 1):
            transition = {"from": current_mode, "to": desired}
            current_mode = desired
            candidate_mode, candidate_count = None, 0
        yield {
            "sample": sample,
            "recommendation": recommendation,
            "runtime_state": {
                "mode": current_mode,
                "transition": transition,
                "policy_execution": "not-implemented",
                "changes_applied": False,
            },
        }
        count += 1
        if stop_after is None or count < stop_after:
            time.sleep(interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="Observe ALPHA OS resources and recommend a safe runtime mode.")
    parser.add_argument("--sample-only", action="store_true", help="Emit observations without a policy recommendation.")
    parser.add_argument("--watch", action="store_true", help="Continuously observe and emit stable mode transitions.")
    parser.add_argument("--interval", type=float, default=10.0, help="Sampling interval in seconds; minimum 2.")
    parser.add_argument("--samples", type=int, default=None, help="Stop after N samples; default runs until interrupted.")
    args = parser.parse_args()
    try:
        if args.watch:
            if args.samples is not None and args.samples < 1:
                raise ValueError("--samples debe ser mayor que cero.")
            for event in watch(args.interval, args.samples):
                print(json.dumps(event, sort_keys=True), flush=True)
        else:
            sample = observe()
            result = {"sample": sample} if args.sample_only else {"sample": sample, "recommendation": recommend(sample)}
            print(json.dumps(result, indent=2, sort_keys=True))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
