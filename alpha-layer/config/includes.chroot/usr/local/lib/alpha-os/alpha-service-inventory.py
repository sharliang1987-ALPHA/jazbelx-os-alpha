"""Read-only, bounded inventory of systemd services for ALPHA OS."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

SYSTEMD_RUNTIME = Path("/run/systemd/system")
PID1_COMM = Path("/proc/1/comm")
SYSTEMCTL = "/usr/bin/systemctl"
TIMEOUT_SECONDS = 3
MAX_SERVICES = 500
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.@:-]{1,160}$")


def _systemd_available(runtime_path: Path, pid1_path: Path) -> tuple[bool, str]:
    try:
        runtime_present = runtime_path.is_dir()
        pid1 = pid1_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return False, "systemd-detection-unavailable"
    if not runtime_present or pid1 != "systemd":
        return False, "systemd-not-running"
    return True, "available"


def inventory(
    runtime_path: Path | str = SYSTEMD_RUNTIME,
    pid1_path: Path | str = PID1_COMM,
    systemctl: str = SYSTEMCTL,
    runner=subprocess.run,
) -> dict[str, Any]:
    available, reason = _systemd_available(Path(runtime_path), Path(pid1_path))
    base = {
        "schema_version": 1,
        "observer": "alpha-service-inventory",
        "mode": "read-only",
        "available": available,
        "source": "systemd",
        "services": [],
    }
    if not available:
        return {**base, "status": "unavailable", "reason": reason}
    if not Path(systemctl).is_file():
        return {**base, "available": False, "status": "unavailable", "reason": "systemctl-not-found"}
    try:
        result = runner(
            [
                systemctl, "list-units", "--type=service", "--all",
                "--no-legend", "--no-pager", "--plain",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            check=False,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        )
    except subprocess.TimeoutExpired:
        return {**base, "available": False, "status": "error", "reason": "systemctl-timeout"}
    except OSError:
        return {**base, "available": False, "status": "error", "reason": "systemctl-execution-failed"}
    if result.returncode != 0:
        return {**base, "available": False, "status": "error", "reason": "systemctl-query-failed"}

    services = []
    malformed = 0
    for line in result.stdout.splitlines():
        fields = line.split(None, 4)
        if len(fields) < 4:
            malformed += 1
            continue
        unit, load, active, sub = fields[:4]
        description = fields[4] if len(fields) == 5 else ""
        if not unit.endswith(".service") or not SAFE_NAME.fullmatch(unit):
            malformed += 1
            continue
        services.append({
            "unit": unit,
            "load": load[:32],
            "active": active[:32],
            "sub": sub[:32],
            "description": description[:160],
        })
        if len(services) >= MAX_SERVICES:
            break
    return {
        **base,
        "status": "observed",
        "services": services,
        "service_count": len(services),
        "failed_count": sum(1 for item in services if item["active"] == "failed"),
        "scan_truncated": len(services) >= MAX_SERVICES,
        "malformed_rows": malformed,
    }


def main() -> int:
    print(json.dumps(inventory(), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
