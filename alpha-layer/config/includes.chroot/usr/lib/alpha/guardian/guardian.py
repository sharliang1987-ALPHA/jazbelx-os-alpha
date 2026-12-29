#!/usr/bin/python3
"""ALPHA GUARDIAN v0.2 - early boot and bounded graphical recovery."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import time
import socket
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
    probe_stale = policy.get("x11_probe_stale_seconds", 60)
    if not isinstance(probe_stale, int) or not 30 <= probe_stale <= 180:
        raise ValueError("x11_probe_stale_seconds must be between 30 and 180")
    return {
        "units": sorted(set(units)),
        "max_restarts_per_hour": limit,
        "desktop_boot_grace_seconds": grace,
        "x11_probe_stale_seconds": probe_stale,
    }


def _run(argv: list[str], timeout: int = COMMAND_TIMEOUT_SECONDS) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, check=False, capture_output=True, text=True, timeout=timeout,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"},
    )


def _run_systemctl(*args: str) -> subprocess.CompletedProcess[str]:
    return _run(["/usr/bin/systemctl", *args])


def unit_state(unit: str) -> str:
    """Distinguish a healthy/inactive unit from a systemd query failure."""
    result = _run_systemctl("is-failed", unit)
    if result.returncode == 0:
        return "failed"
    state = _run_systemctl("show", unit, "--property=LoadState", "--property=ActiveState", "--value")
    if state.returncode != 0:
        return "unknown"
    values = [line.strip() for line in (state.stdout or "").splitlines() if line.strip()]
    if len(values) != 2 or values[0] not in {"loaded", "masked", "not-found", "error"}:
        return "unknown"
    if values[1] == "failed":
        return "failed"
    if values[0] == "loaded" and values[1] in {"active", "inactive", "activating", "deactivating"}:
        return "not-failed"
    return "unknown"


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


def _event_severity(event: str) -> str:
    if event in {"repair_failed", "repair_verification_failed", "diagnostic_error",
                 "desktop_incomplete", "guardian_crash"}:
        return "critical"
    if event in {"service_failed", "desktop_component_degraded", "repair_blocked",
                 "desktop_diagnostic_uncertain"}:
        return "warning"
    if event in {"repair_requested", "desktop_recovered"}:
        return "recovery"
    return "info"


def _notify_alpha(record: dict[str, Any]) -> str:
    """Best-effort datagram handoff; sendto is NOT an acknowledgement from ALPHA."""
    endpoint = Path("/run/alpha/guardian-events.sock")
    payload = (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    try:
        if not endpoint.exists():
            return "queued-no-listener"
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
            channel.settimeout(0.25)
            channel.sendto(payload, str(endpoint))
        # Datagram send success proves only local kernel acceptance. No receiver
        # identity, durable commit, or application-level ACK is established.
        return "sent-unacknowledged"
    except (OSError, TimeoutError) as exc:
        LOG.warning("ALPHA event delivery deferred: %s", str(exc)[:200])
        return "queued-delivery-error"


def report(event: str, **details: Any) -> None:
    """Persist a structured incident before attempting an unacknowledged handoff."""
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {
        "schema": "alpha.guardian.event.v1",
        "event_id": __import__("uuid").uuid4().hex,
        "timestamp": time.time(),
        "event": event,
        "severity": _event_severity(event),
        "source": "guardian",
        **details,
    }
    path = STATE_DIR / "guardian-report.jsonl"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        payload = (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        view = memoryview(payload)
        while view:
            written = os.write(fd, view)
            if written <= 0:
                raise OSError("short write while persisting Guardian event")
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        from guardian_bridge import enqueue
        enqueue(record)
        delivery = "durably-queued-awaiting-alpha-ack"
    except Exception as exc:
        LOG.exception("Guardian event queue persistence failed: %s", str(exc)[:200])
        delivery = "queue-persistence-failed"
    LOG.info("%s severity=%s alpha_delivery=%s event_id=%s %s", event, record["severity"],
             delivery, record["event_id"], json.dumps(details, ensure_ascii=False, sort_keys=True))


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
    state = unit_state(unit)
    if state == "unknown":
        report("diagnostic_error", component=unit, error="systemd-state-unknown")
        return "diagnostic-error"
    if state != "failed":
        return "healthy-or-not-failed"
    report("service_failed", unit=unit)
    return restart_unit(unit, max_restarts_per_hour, "systemd-reports-failed", now)


def process_present(name: str) -> bool | str:
    """Return presence, absence, or unknown; pgrep errors must never trigger repair."""
    try:
        result = _run(["/usr/bin/pgrep", "-x", name])
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    return "unknown"


def openbox_session_status() -> str:
    """Return ready, missing, or unknown; journal failures are not boot failures."""
    try:
        result = _run([
            "/usr/bin/journalctl", "-b", "-t", "alpha-os-openbox",
            "--grep", "ALPHA_OS_OPENBOX_SESSION_READY", "-n", "1", "--no-pager",
        ])
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if "ALPHA_OS_OPENBOX_SESSION_READY" in (result.stdout or ""):
        return "ready"
    if result.returncode == 1 and not (result.stderr or "").strip():
        return "missing"
    return "unknown"


def openbox_session_ready() -> bool:
    """Compatibility helper for callers that only need a positive proof."""
    return openbox_session_status() == "ready"


def x11_probe_status(stale_after: int = 60, now: float | None = None) -> str:
    """Read the latest session-owned X11 probe; never treat journal errors as failure."""
    try:
        result = _run([
            "/usr/bin/journalctl", "-b", "-t", "alpha-session-supervisor",
            "--grep", "X11_PROBE_(OK|FAILED|UNAVAILABLE)", "-n", "2", "--output=json", "--no-pager",
        ])
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if result.returncode == 1 and not lines and not (result.stderr or "").strip():
        return "missing"
    if result.returncode != 0:
        return "unknown"
    if not lines:
        return "missing"
    try:
        entries = [json.loads(line) for line in lines[-2:]]
        latest = entries[-1]
        message = latest.get("MESSAGE", "")
        timestamp_us = int(latest["__REALTIME_TIMESTAMP"])
        age = (time.time() if now is None else now) - timestamp_us / 1_000_000
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return "unknown"
    if age < -5:
        return "unknown"
    if age > stale_after:
        return "stale"
    if message == "X11_PROBE_OK":
        return "responsive"
    if message == "X11_PROBE_UNAVAILABLE":
        return "unknown"
    # One failed request may be transient. Require two consecutive failures
    # before allowing Guardian to consider a LightDM recovery.
    if message == "X11_PROBE_FAILED":
        if len(entries) < 2 or any(item.get("MESSAGE") != "X11_PROBE_FAILED" for item in entries):
            return "unknown"
        return "unresponsive"
    return "unknown"




def display_output_status(stale_after: int = 60, now: float | None = None) -> str:
    """Verify that XRandR reports a connected output with an active display mode."""
    try:
        result = _run([
            "/usr/bin/journalctl", "-b", "-t", "alpha-session-supervisor",
            "--grep", "DISPLAY_OUTPUT_(OK|FAILED|PROBE_UNAVAILABLE)",
            "-n", "2", "--output=json", "--no-pager",
        ])
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if result.returncode == 1 and not lines and not (result.stderr or "").strip():
        return "missing"
    if result.returncode != 0 or not lines:
        return "unknown" if result.returncode != 1 else "missing"
    try:
        entries = [json.loads(line) for line in lines[-2:]]
        latest = entries[-1]
        message = latest.get("MESSAGE", "")
        age = (time.time() if now is None else now) - int(latest["__REALTIME_TIMESTAMP"]) / 1_000_000
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return "unknown"
    if age < -5:
        return "unknown"
    if age > stale_after:
        return "stale"
    if message == "DISPLAY_OUTPUT_OK":
        return "ready"
    if message == "DISPLAY_OUTPUT_PROBE_UNAVAILABLE":
        return "unknown"
    if message == "DISPLAY_OUTPUT_FAILED":
        if len(entries) < 2 or any(item.get("MESSAGE") != "DISPLAY_OUTPUT_FAILED" for item in entries):
            return "unknown"
        return "missing"
    return "unknown"



def openbox_wm_status(stale_after: int = 60, now: float | None = None) -> str:
    """Verify that an EWMH window manager owns the X11 root window."""
    try:
        result = _run([
            "/usr/bin/journalctl", "-b", "-t", "alpha-session-supervisor",
            "--grep", "OPENBOX_WM_(OK|FAILED|PROBE_UNAVAILABLE)",
            "-n", "2", "--output=json", "--no-pager",
        ])
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if result.returncode == 1 and not lines and not (result.stderr or "").strip():
        return "missing"
    if result.returncode != 0 or not lines:
        return "unknown" if result.returncode != 1 else "missing"
    try:
        entries = [json.loads(line) for line in lines[-2:]]
        latest = entries[-1]
        message = latest.get("MESSAGE", "")
        timestamp_us = int(latest["__REALTIME_TIMESTAMP"])
        age = (time.time() if now is None else now) - timestamp_us / 1_000_000
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return "unknown"
    if age < -5:
        return "unknown"
    if age > stale_after:
        return "stale"
    if message == "OPENBOX_WM_OK":
        return "ready"
    if message == "OPENBOX_WM_PROBE_UNAVAILABLE":
        return "unknown"
    if message == "OPENBOX_WM_FAILED":
        if len(entries) < 2 or any(item.get("MESSAGE") != "OPENBOX_WM_FAILED" for item in entries):
            return "unknown"
        return "missing"
    return "unknown"



def openbox_config_status(stale_after: int = 120, now: float | None = None) -> str:
    """Check whether the session supervisor can reconfigure the live Openbox instance."""
    try:
        result = _run([
            "/usr/bin/journalctl", "-b", "-t", "alpha-session-supervisor",
            "--grep", "OPENBOX_CONFIG_(OK|FAILED|PROBE_UNAVAILABLE)",
            "-n", "2", "--output=json", "--no-pager",
        ])
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if result.returncode == 1 and not lines:
        return "missing" if not (result.stderr or "").strip() else "unknown"
    if result.returncode != 0 or not lines:
        return "unknown"
    try:
        entries = [json.loads(line) for line in lines[-2:]]
        latest = entries[-1]
        age = (time.time() if now is None else now) - int(latest["__REALTIME_TIMESTAMP"]) / 1_000_000
        message = latest.get("MESSAGE", "")
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return "unknown"
    if age < -5:
        return "unknown"
    if age > stale_after:
        return "stale"
    if message == "OPENBOX_CONFIG_OK":
        return "valid"
    if message == "OPENBOX_CONFIG_PROBE_UNAVAILABLE":
        return "unknown"
    if message == "OPENBOX_CONFIG_FAILED":
        if len(entries) < 2 or any(item.get("MESSAGE") != "OPENBOX_CONFIG_FAILED" for item in entries):
            return "unknown"
        return "invalid"
    return "unknown"


def tint2_window_status(stale_after: int = 60, now: float | None = None) -> str:
    """Verify a mapped, viewable tint2 client window from the session supervisor."""
    try:
        result = _run([
            "/usr/bin/journalctl", "-b", "-t", "alpha-session-supervisor",
            "--grep", "TINT2_WINDOW_(VISIBLE|NOT_VISIBLE|MISSING|PROBE_UNAVAILABLE)",
            "-n", "2", "--output=json", "--no-pager",
        ])
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if result.returncode == 1 and not lines and not (result.stderr or "").strip():
        return "missing"
    if result.returncode != 0 or not lines:
        return "unknown" if result.returncode != 1 else "missing"
    try:
        entries = [json.loads(line) for line in lines[-2:]]
        latest = entries[-1]
        message = latest.get("MESSAGE", "")
        age = (time.time() if now is None else now) - int(latest["__REALTIME_TIMESTAMP"]) / 1_000_000
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return "unknown"
    if age < -5:
        return "unknown"
    if age > stale_after:
        return "stale"
    if message == "TINT2_WINDOW_VISIBLE":
        return "visible"
    if message == "TINT2_WINDOW_PROBE_UNAVAILABLE":
        return "unknown"
    if message in {"TINT2_WINDOW_MISSING", "TINT2_WINDOW_NOT_VISIBLE"}:
        if len(entries) < 2 or any(item.get("MESSAGE") not in {
            "TINT2_WINDOW_MISSING", "TINT2_WINDOW_NOT_VISIBLE"
        } for item in entries):
            return "unknown"
        return "missing"
    return "unknown"



def pcmanfm_desktop_status(stale_after: int = 60, now: float | None = None) -> str:
    """Verify that PCManFM has a mapped desktop window, not merely a running process."""
    try:
        result = _run([
            "/usr/bin/journalctl", "-b", "-t", "alpha-session-supervisor",
            "--grep", "PCMANFM_DESKTOP_(VISIBLE|MISSING|PROBE_UNAVAILABLE)",
            "-n", "2", "--output=json", "--no-pager",
        ])
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if result.returncode == 1 and not lines:
        return "missing" if not (result.stderr or "").strip() else "unknown"
    if result.returncode != 0 or not lines:
        return "unknown"
    try:
        entries = [json.loads(line) for line in lines[-2:]]
        latest = entries[-1]
        age = (time.time() if now is None else now) - int(latest["__REALTIME_TIMESTAMP"]) / 1_000_000
        message = latest.get("MESSAGE", "")
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return "unknown"
    if age < -5:
        return "unknown"
    if age > stale_after:
        return "stale"
    if message == "PCMANFM_DESKTOP_VISIBLE":
        return "visible"
    if message == "PCMANFM_DESKTOP_PROBE_UNAVAILABLE":
        return "unknown"
    if message == "PCMANFM_DESKTOP_MISSING":
        if len(entries) < 2 or any(item.get("MESSAGE") != "PCMANFM_DESKTOP_MISSING" for item in entries):
            return "unknown"
        return "missing"
    return "unknown"

def desktop_snapshot(x11_stale_after: int = 60) -> dict[str, bool | str]:
    """Combine process presence, Openbox/EWMH ownership, and live X11 responsiveness."""
    xorg = process_present("Xorg") or process_present("Xorg.wrap")
    openbox = process_present("openbox")
    tint2 = process_present("tint2")
    return {
        "xorg": xorg,
        "openbox": openbox,
        "openbox_autostart": openbox_session_status(),
        "openbox_wm": openbox_wm_status(x11_stale_after),
        "display_output": display_output_status(x11_stale_after),
        "openbox_config": openbox_config_status(x11_stale_after),
        "x11_probe": x11_probe_status(x11_stale_after),
        "tint2_window": tint2_window_status(x11_stale_after),
        "pcmanfm_desktop": pcmanfm_desktop_status(x11_stale_after),
        "tint2": tint2,
    }


def collect_graphics_diagnostics() -> dict[str, str]:
    """Collect bounded read-only evidence; never execute repair commands from logs."""
    diagnostics: dict[str, str] = {}
    commands = {
        "lightdm": ["/usr/bin/journalctl", "-b", "-u", "lightdm.service", "-n", "35", "--no-pager"],
        "xorg": ["/usr/bin/journalctl", "-b", "-t", "Xorg", "-n", "35", "--no-pager"],
    }
    for name, argv in commands.items():
        try:
            result = _run(argv, timeout=10)
            output = (result.stdout or result.stderr or "").strip()
            diagnostics[name] = output[-3500:] if output else "no-journal-output"
        except (OSError, subprocess.SubprocessError) as exc:
            diagnostics[name] = "diagnostic-unavailable:" + str(exc)[:300]
    # Debian/Xorg may write its primary diagnostics to a file rather than journald.
    try:
        xorg_log = Path("/var/log/Xorg.0.log")
        if xorg_log.is_file():
            with xorg_log.open("rb") as handle:
                handle.seek(max(0, xorg_log.stat().st_size - 3500))
                diagnostics["xorg_file"] = handle.read(3500).decode("utf-8", errors="replace")
        else:
            diagnostics["xorg_file"] = "no-Xorg.0.log"
    except OSError as exc:
        diagnostics["xorg_file"] = "diagnostic-unavailable:" + str(exc)[:300]
    return diagnostics


def _desktop_state_path() -> Path:
    return STATE_DIR / "desktop-state.json"


def _read_desktop_state() -> str | None:
    try:
        value = json.loads(_desktop_state_path().read_text(encoding="utf-8")).get("status")
        return value if isinstance(value, str) else None
    except (OSError, ValueError, TypeError):
        return None


def _write_desktop_state(status: str) -> None:
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = _desktop_state_path()
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"status": status}) + "\n", encoding="utf-8")
    os.chmod(temp, 0o600)
    temp.replace(path)


def check_desktop(policy: dict[str, Any], elapsed: float | None = None) -> dict[str, Any]:
    age = time.monotonic() - BOOT_MONOTONIC if elapsed is None else elapsed
    snapshot = desktop_snapshot(policy.get("x11_probe_stale_seconds", 60))
    unknown = [name for name, value in snapshot.items() if value == "unknown"]
    missing = [name for name, value in snapshot.items()
               if value is False or value in {"missing", "stale", "unresponsive", "invalid"}]
    previous = _read_desktop_state()
    if unknown:
        reason = "desktop-diagnostic-uncertain:" + ",".join(unknown)
        if previous != reason:
            report("desktop_diagnostic_uncertain", components=snapshot, unknown=unknown,
                   action="no-automatic-restart")
            _write_desktop_state(reason)
        return {"status": "diagnostic-uncertain", "components": snapshot, "unknown": unknown}
    if not missing:
        if previous not in (None, "ready"):
            report("desktop_recovered", components=snapshot, recovered_from=previous)
        _write_desktop_state("ready")
        return {"status": "ready", "components": snapshot}
    if age < policy["desktop_boot_grace_seconds"]:
        _write_desktop_state("booting")
        return {"status": "booting", "components": snapshot, "missing": missing}
    core_missing = [name for name in ("xorg", "openbox", "openbox_autostart", "openbox_wm", "display_output", "openbox_config", "x11_probe", "pcmanfm_desktop")
                    if snapshot.get(name) is False or snapshot.get(name) in {"missing", "stale", "unresponsive", "invalid"}]
    if not core_missing:
        # tint2 is supervised inside the logged-in Openbox session. Do not tear
        # down a healthy graphical session to repair a single panel process.
        reason = "desktop-degraded:" + ",".join(missing)
        if previous != reason:
            report("desktop_component_degraded", components=snapshot, missing=missing,
                   recovery_owner="openbox-session-supervisor")
            _write_desktop_state(reason)
        return {"status": "component-recovery-pending", "components": snapshot, "missing": missing}
    reason = "desktop-components-missing:" + ",".join(core_missing)
    if previous != reason:
        report("desktop_incomplete", components=snapshot, missing=core_missing, boot_age_seconds=int(age))
        _write_desktop_state(reason)
    # Avoid repeatedly restarting LightDM while the previous recovery is settling.
    cooldown_path = STATE_DIR / "desktop-recovery.json"
    now = time.time()
    try:
        last_attempt = float(json.loads(cooldown_path.read_text(encoding="utf-8")).get("last_attempt", 0))
    except (OSError, ValueError, TypeError):
        last_attempt = 0.0
    if now - last_attempt < 120:
        return {"status": "recovery-cooldown", "components": snapshot, "missing": missing}
    diagnostics = collect_graphics_diagnostics()
    report("desktop_diagnostics", diagnostics=diagnostics)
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
    try:
        from guardian_bridge import start as start_bridge
        start_bridge()
    except Exception:
        LOG.exception("Guardian bridge failed to start; durable queue remains active")
    report("guardian_started", units=policy["units"], desktop_boot_grace_seconds=policy["desktop_boot_grace_seconds"])
    while True:
        run_once(policy)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
