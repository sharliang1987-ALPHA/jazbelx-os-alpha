#!/usr/bin/python3
"""ALPHA GUARDIAN v0.1 - bounded systemd service recovery.

This daemon only inspects and restarts explicitly allow-listed systemd units.
It never invokes a shell, accepts model-generated commands, changes packages,
or writes outside its state directory.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

POLICY_PATH = Path(os.environ.get(
    "ALPHA_GUARDIAN_POLICY",
    "/etc/alpha-guardian/policy.json",
))
STATE_DIR = Path(os.environ.get(
    "ALPHA_GUARDIAN_STATE",
    "/var/lib/alpha-guardian",
))
POLL_SECONDS = 60
COMMAND_TIMEOUT_SECONDS = 15
LOG = logging.getLogger("alpha-guardian")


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
    return {"units": sorted(set(units)), "max_restarts_per_hour": limit}


def _run_systemctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/usr/bin/systemctl", *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=COMMAND_TIMEOUT_SECONDS,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"},
    )


def unit_state(unit: str) -> str:
    result = _run_systemctl("is-failed", unit)
    # systemctl is-failed returns 0 only for the failed state. "inactive",
    # "activating", "active", and "unknown" are not repair triggers.
    if result.returncode == 0:
        return "failed"
    return "not-failed"


def _state_path(unit: str) -> Path:
    safe = unit.replace("@", "_").replace(".", "_")
    return STATE_DIR / (safe + ".json")


def _read_attempts(unit: str, now: float) -> list[float]:
    path = _state_path(unit)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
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
    temporary.write_text(
        json.dumps({"restart_attempts": attempts}, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def repair_failed_unit(unit: str, max_restarts_per_hour: int, now: float | None = None) -> str:
    current = time.time() if now is None else now
    if unit_state(unit) != "failed":
        return "healthy-or-not-failed"

    attempts = _read_attempts(unit, current)
    if len(attempts) >= max_restarts_per_hour:
        LOG.error("repair blocked: restart limit reached for %s", unit)
        return "restart-limit-reached"

    LOG.warning("detected failed service: %s", unit)
    _write_attempts(unit, attempts + [current])
    result = _run_systemctl("restart", unit)
    if result.returncode != 0:
        LOG.error("restart failed for %s: %s", unit, (result.stderr or "").strip()[:500])
        return "restart-failed"

    # Verify the service leaves the failed state; do not claim full application
    # health from a successful systemctl command alone.
    time.sleep(2)
    if unit_state(unit) == "failed":
        LOG.error("service remains failed after restart: %s", unit)
        return "verification-failed"
    LOG.info("restart command accepted and failed state cleared: %s", unit)
    return "restart-requested"


def run_once(policy: dict[str, Any]) -> dict[str, str]:
    results: dict[str, str] = {}
    for unit in policy["units"]:
        try:
            results[unit] = repair_failed_unit(unit, policy["max_restarts_per_hour"])
        except (OSError, subprocess.SubprocessError) as exc:
            LOG.exception("guardian check failed for %s: %s", unit, exc)
            results[unit] = "diagnostic-error"
    return results


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        policy = load_policy()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        LOG.critical("invalid Guardian policy; refusing to run: %s", exc)
        return 2

    LOG.info(
        "ALPHA GUARDIAN started; units=%s; restart_limit_per_hour=%d",
        ",".join(policy["units"]),
        policy["max_restarts_per_hour"],
    )
    while True:
        run_once(policy)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
