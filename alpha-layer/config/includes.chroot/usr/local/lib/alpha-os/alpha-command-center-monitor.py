#!/usr/bin/env python3
"""Read-only bridge from the resource observer to the local event journal.

Emits only coarse resource metadata on material changes or a bounded heartbeat.
It never inspects process command lines, environment variables, services, or user
content. It never applies resource recommendations or executes commands.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parent


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot-load-{name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _bucket(value: Any, width: float) -> int | None:
    if not isinstance(value, (int, float)):
        return None
    return int(value // width)


def fingerprint(sample: dict[str, Any], recommendation: dict[str, Any]) -> tuple[Any, ...]:
    cpu = sample.get("cpu") or {}
    memory = sample.get("memory") or {}
    thermal = sample.get("thermal") or {}
    power = sample.get("power") or {}
    return (
        recommendation.get("mode"),
        _bucket(cpu.get("load_per_cpu"), 0.5),
        _bucket(memory.get("used_percent"), 5),
        _bucket(thermal.get("max_c"), 5),
        _bucket(power.get("battery_percent"), 10),
        power.get("battery_status", "unknown"),
    )


def make_event(sample: dict[str, Any], recommendation: dict[str, Any]) -> dict[str, Any]:
    cpu = sample.get("cpu") or {}
    memory = sample.get("memory") or {}
    thermal = sample.get("thermal") or {}
    power = sample.get("power") or {}
    details = {
        "mode": str(recommendation.get("mode", "unknown")),
        "load_per_cpu": cpu.get("load_per_cpu"),
        "memory_used_percent": memory.get("used_percent"),
        "max_temperature_c": thermal.get("max_c"),
        "battery_percent": power.get("battery_percent"),
        "battery_status": str(power.get("battery_status", "unknown")),
        "execution": "recommendation-only",
    }
    severity = "warning" if any(
        signal in recommendation.get("signals", [])
        for signal in ("thermal-critical", "memory-critical")
    ) else "info"
    return {
        "source": "resource-manager",
        "event_type": "resource.sample",
        "severity": severity,
        "status": "observed",
        "summary": f"Recursos observados; perfil recomendado: {details['mode']}.",
        "details": details,
    }


def run_once(observer, journal, journal_path: Path) -> dict[str, Any]:
    sample = observer.observe()
    recommendation = observer.recommend(sample)
    event = journal.append_event(make_event(sample, recommendation), journal_path)
    return {
        "status": "recorded",
        "event_id": event["event_id"],
        "mode": recommendation["mode"],
        "observed_at_unix": sample["observed_at_unix"],
    }


def watch(observer, journal, journal_path: Path, interval: float,
          heartbeat: float, samples: int | None = None):
    if interval < 2:
        raise ValueError("interval-minimum-is-2-seconds")
    if heartbeat < interval:
        raise ValueError("heartbeat-must-be-at-least-the-interval")
    previous = None
    last_recorded = 0.0
    count = 0
    while samples is None or count < samples:
        sample = observer.observe()
        recommendation = observer.recommend(sample)
        current = fingerprint(sample, recommendation)
        now = time.monotonic()
        changed = current != previous
        due = now - last_recorded >= heartbeat
        if changed or due:
            event = journal.append_event(make_event(sample, recommendation), journal_path)
            last_recorded = now
            previous = current
            yield {
                "status": "recorded",
                "reason": "material-change" if changed else "heartbeat",
                "event_id": event["event_id"],
                "mode": recommendation["mode"],
            }
        else:
            yield {"status": "unchanged", "mode": recommendation["mode"]}
        count += 1
        if samples is None or count < samples:
            time.sleep(interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="Vincular observación de recursos con el diario local de ALPHA.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="Registrar una muestra.")
    mode.add_argument("--watch", action="store_true", help="Monitorizar con cambios y latido limitado.")
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--heartbeat", type=float, default=60.0)
    parser.add_argument("--samples", type=int, default=None)
    parser.add_argument("--journal", type=Path, default=None)
    args = parser.parse_args()

    try:
        observer = _load_module("alpha_resource_manager", BASE / "alpha-resource-manager.py")
        journal = _load_module("alpha_event_journal", BASE / "alpha-event-journal.py")
        journal_path = args.journal or journal.DEFAULT_PATH
        if args.once:
            print(json.dumps(run_once(observer, journal, journal_path), ensure_ascii=False))
            return 0
        if args.samples is not None and args.samples < 1:
            raise ValueError("samples-must-be-positive")
        for result in watch(observer, journal, journal_path, args.interval,
                            args.heartbeat, args.samples):
            print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
