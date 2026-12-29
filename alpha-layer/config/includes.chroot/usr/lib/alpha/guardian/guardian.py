#!/usr/bin/python3
"""ALPHA GUARDIAN v0.2 - early boot and bounded graphical recovery."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

POLICY_PATH = Path(os.environ.get("ALPHA_GUARDIAN_POLICY", "/etc/alpha-guardian/policy.json"))
STATE_DIR = Path(os.environ.get("ALPHA_GUARDIAN_STATE", "/var/lib/alpha-guardian"))
POLL_SECONDS = 15
COMMAND_TIMEOUT_SECONDS = 15
LOG = logging.getLogger("alpha-guardian")
BOOT_MONOTONIC = time.monotonic()


def load_policy(path: Path = POLICY_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        policy = json.load(handle)
    units = policy.get("units")
    if not isinstance(units, list) or not units:
        raise ValueError("policy must contain a non-empty units list")
    for unit in units:
        if not isinstance(unit, str) or not unit.endswith(".service"):
            raise ValueError("only explicit systemd .service unit names are allowed")
        if any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.@-" for c in unit):
            raise ValueError("invalid systemd unit name")
    limit = policy.get("max_restarts_per_hour", 2)
    if not isinstance(limit, int) or not 1 <= limit <= 5:
        raise ValueError("max_restarts_per_hour must be between 1 and 5")
    grace = policy.get("desktop_boot_grace_seconds", 180)
    if not isinstance(grace, int) or not 60 <= grace <= 600:
        raise ValueError("desktop_boot_grace_seconds must be between 60 and 600")
    return {
        "units": sorted(set(units)),
        "max_restarts_per_hour": limit,
        "desktop_boot_grace_seconds": grace,
    }


def _run(argv: list[str], timeout: int = COMMAND_TIMEOUT_SECONDS) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, check=False, capture_output=True, text=True, timeout=timeout,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"},
    )


def _run_systemctl(*args: str) -> subprocess.CompletedProcess[str]:
    return _run(["/usr/bin/systemctl", *args])


def unit_state(unit: str) -> str:
    result = _run_systemctl("is-failed", unit)
    return "failed" if result.returncode == 0 else "not-failed"


def _state_path(unit: str) -> Path:
    safe = unit.replace("@", "_").replace(".", "_")
    return STATE_DIR / (safe + ".json")


def _read_attempts(unit: str, now: float) -> list[float]:
    try:
        data = json.loads(_state_path(unit).read_text(encoding="utf-8"))
        values = data.get("restart_attempts", [])
        if not isinstance(values, list):
            return []
        return [float(v) for v in values if isinstance(v, (int, float)) and now - float(v) < 3600]
    except (OSError, ValueError, TypeError):
        return []


def _write_attempts(unit: str, attempts: list[float]) -> None:
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = _state_path(unit)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"restart_attempts": attempts}, separators=(",", ":")) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def report(event: str, **details: Any) -> None:
    """Append a private, machine-readable incident/recovery record."""
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {"timestamp": time.time(), "event": event, **details}
    path = STATE_DIR / "guardian-report.jsonl"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    LOG.info("%s %s", event, json.dumps(details, ensure_ascii=False, sort_keys=True))


def restart_unit(unit: str, max_restarts_per_hour: int, reason: str, now: float | None = None) -> str:
    current = time.time() if now is None else now
    attempts = _read_attempts(unit, current)
    if len(attempts) >= max_restarts_per_hour:
        report("repair_blocked", unit=unit, reason=reason, detail="restart-limit-reached")
        return "restart-limit-reached"
    _write_attempts(unit, attempts + [current])
    result = _run_systemctl("restart", unit)
    if result.returncode != 0:
        report("repair_failed", unit=unit, reason=reason, stderr=(result.stderr or "")[:500])
        return "restart-failed"
    time.sleep(3)
    active = _run_systemctl("is-active", unit)
    if active.returncode != 0:
        report("repair_verification_failed", unit=unit, reason=reason, active_state=(active.stdout or "").strip())
        return "verification-failed"
    report("repair_requested", unit=unit, reason=reason, verification="unit-active")
    return "restart-requested"


def repair_failed_unit(unit: str, max_restarts_per_hour: int, now: float | None = None) -> str:
    if unit_state(unit) != "failed":
        return "healthy-or-not-failed"
    report("service_failed", unit=unit)
    return restart_unit(unit, max_restarts_per_hour, "systemd-reports-failed", now)


def process_present(name: str) -> bool:
    result = _run(["/usr/bin/pgrep", "-x", name])
    return result.returncode == 0


def desktop_snapshot() -> dict[str, bool]:
    """Check observable graphical-session processes without assuming LightDM=desktop."""
    return {
        "xorg": process_present("Xorg") or process_present("Xorg.wrap"),
        "openbox": process_present("openbox"),
        "tint2": process_present("tint2"),
    }


def check_desktop(policy: dict[str, Any], elapsed: float | None = None) -> dict[str, Any]:
    age = time.monotonic() - BOOT_MONOTONIC if elapsed is None else elapsed
    snapshot = desktop_snapshot()
    missing = [name for name, present in snapshot.items() if not present]
    if not missing:
        return {"status": "ready", "components": snapshot}
    if age < policy["desktop_boot_grace_seconds"]:
        return {"status": "booting", "components": snapshot, "missing": missing}
    reason = "desktop-components-missing:" + ",".join(missing)
    report("desktop_incomplete", components=snapshot, missing=missing, boot_age_seconds=int(age))
    # Avoid repeatedly restarting LightDM while the previous recovery is settling.
    cooldown_path = STATE_DIR / "desktop-recovery.json"
    now = time.time()
    try:
        last_attempt = float(json.loads(cooldown_path.read_text(encoding="utf-8")).get("last_attempt", 0))
    except (OSError, ValueError, TypeError):
        last_attempt = 0.0
    if now - last_attempt < 120:
        return {"status": "recovery-cooldown", "components": snapshot, "missing": missing}
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = cooldown_path.with_suffix(".tmp")
    temp.write_text(json.dumps({"last_attempt": now}) + "\n", encoding="utf-8")
    os.chmod(temp, 0o600)
    temp.replace(cooldown_path)
    # Restart only the display manager, and only after the boot grace period.
    # The shared per-unit hourly budget prevents an endless graphical restart loop.
    result = restart_unit("lightdm.service", policy["max_restarts_per_hour"], reason)
    return {"status": "recovery-attempted", "components": snapshot, "missing": missing, "recovery": result}


def run_once(policy: dict[str, Any]) -> dict[str, Any]:
    results: dict[str, Any] = {"services": {}, "desktop": {}}
    for unit in policy["units"]:
        try:
            results["services"][unit] = repair_failed_unit(unit, policy["max_restarts_per_hour"])
        except (OSError, subprocess.SubprocessError) as exc:
            LOG.exception("guardian service check failed for %s", unit)
            report("diagnostic_error", component=unit, error=str(exc))
            results["services"][unit] = "diagnostic-error"
    try:
        results["desktop"] = check_desktop(policy)
    except (OSError, subprocess.SubprocessError) as exc:
        LOG.exception("guardian desktop check failed")
        report("diagnostic_error", component="desktop", error=str(exc))
        results["desktop"] = {"status": "diagnostic-error"}
    return results


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        policy = load_policy()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        LOG.critical("invalid Guardian policy; refusing to run: %s", exc)
        return 2
    report("guardian_started", units=policy["units"], desktop_boot_grace_seconds=policy["desktop_boot_grace_seconds"])
    while True:
        run_once(policy)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
