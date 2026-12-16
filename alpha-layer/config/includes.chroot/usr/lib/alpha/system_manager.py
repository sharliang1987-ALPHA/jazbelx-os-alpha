#!/usr/bin/env python3
"""ALPHA System Manager: scheduled inventory and one-approval update execution."""
from __future__ import annotations
import hashlib, json, os, subprocess, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path
STATE_DIR = Path("/var/lib/alpha/system-manager")
REPORT = STATE_DIR / "update-status.json"

def package_fingerprint(packages):
    payload = json.dumps(sorted(packages), separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

def run_apt_inventory(runner=subprocess.run):
    env = dict(os.environ, LC_ALL="C")
    result = runner(["apt-get", "-s", "-o", "Debug::NoLocking=1", "upgrade"],
                    check=False, capture_output=True, text=True, timeout=120, env=env)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "apt simulation failed").strip())
    upgrades = []
    for line in result.stdout.splitlines():
        if line.startswith("Inst "):
            parts = line.split()
            if len(parts) >= 2:
                upgrades.append(parts[1])
    upgrades = sorted(set(upgrades))
    return {"status":"ok", "checked_at":datetime.now(timezone.utc).isoformat(),
            "upgrade_count":len(upgrades), "packages":upgrades,
            "plan_fingerprint":package_fingerprint(upgrades),
            "execution":"not_performed", "requires_authorization":bool(upgrades),
            "reboot_required":None}

def write_report(data, destination=REPORT):
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".update-status-", dir=str(destination.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n"); stream.flush(); os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)

def apply_updates(expected_fingerprint, runner=subprocess.run, geteuid=os.geteuid, report_destination=REPORT):
    if geteuid() != 0:
        raise PermissionError("La ejecución requiere autorización administrativa.")
    if len(expected_fingerprint) != 64 or any(c not in "0123456789abcdef" for c in expected_fingerprint):
        raise ValueError("Identificador de plan inválido.")
    current = run_apt_inventory(runner=runner)
    if not current["packages"]:
        raise RuntimeError("No hay actualizaciones pendientes.")
    if current["plan_fingerprint"] != expected_fingerprint:
        raise RuntimeError("El plan cambió desde la revisión. Vuelve a comprobar las actualizaciones.")
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive", LC_ALL="C")
    result = runner(["apt-get", "-y", "-o", "Dpkg::Options::=--force-confold", "upgrade"],
                    check=False, capture_output=True, text=True, timeout=1800, env=env)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "apt upgrade failed").strip()
        raise RuntimeError(detail[-4000:])
    report = run_apt_inventory(runner=runner)
    report["execution"] = "completed"
    report["requires_authorization"] = bool(report["packages"])
    report["last_execution_at"] = datetime.now(timezone.utc).isoformat()
    write_report(report, report_destination)
    return report

def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args in ([], ["check"]):
            report = run_apt_inventory(); write_report(report)
        elif len(args) == 2 and args[0] == "apply":
            report = apply_updates(args[1])
        else:
            print("Uso: system_manager.py [check | apply PLAN_FINGERPRINT]", file=sys.stderr)
            return 2
    except (OSError, PermissionError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"ALPHA System Manager: {exc}", file=sys.stderr); return 1
    print(json.dumps(report, ensure_ascii=False, indent=2)); return 0

if __name__ == "__main__":
    raise SystemExit(main())
