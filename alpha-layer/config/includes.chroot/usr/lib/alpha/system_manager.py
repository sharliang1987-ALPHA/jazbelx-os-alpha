#!/usr/bin/env python3
"""ALPHA System Manager: safe, read-only update inventory for the first milestone."""
from __future__ import annotations
import json, os, subprocess, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

STATE_DIR = Path("/var/lib/alpha/system-manager")
REPORT = STATE_DIR / "update-status.json"

def run_apt_inventory():
    env = dict(os.environ, LC_ALL="C")
    result = subprocess.run(
        ["apt-get", "-s", "-o", "Debug::NoLocking=1", "upgrade"],
        check=False, capture_output=True, text=True, timeout=120, env=env,
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "apt simulation failed").strip())
    upgrades = []
    for line in result.stdout.splitlines():
        if line.startswith("Inst "):
            parts = line.split()
            if len(parts) >= 2:
                upgrades.append(parts[1])
    return {
        "status": "ok",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "upgrade_count": len(upgrades),
        "packages": upgrades,
        "execution": "not_performed",
        "requires_authorization": bool(upgrades),
        "reboot_required": None,
    }

def write_report(data, destination=REPORT):
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".update-status-", dir=str(destination.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o640)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in ([], ["check"]):
        print("Uso: alpha-system-manager [check]", file=sys.stderr)
        return 2
    try:
        report = run_apt_inventory()
        write_report(report)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"ALPHA System Manager: no se pudo consultar APT: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
