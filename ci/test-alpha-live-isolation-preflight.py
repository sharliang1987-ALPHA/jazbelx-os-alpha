#!/usr/bin/env python3
"""Live, disposable Linux namespace probe regression test.

A kernel policy denial is an expected environmental result. A malformed result,
supervisor failure, timeout, unreaped child after a reported success, or any
claim that this probe authorizes execution is a test failure.
"""
import json
import subprocess
import sys
from pathlib import Path

binary = Path(sys.argv[1]).resolve()
if not binary.is_file():
    raise SystemExit(f"runtime binary missing: {binary}")


def run_probe(arguments):
    completed = subprocess.run(
        [str(binary), *arguments],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=12,
        check=False,
    )
    try:
        payload = json.loads(completed.stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        raise AssertionError(
            f"{arguments}: invalid JSON output; rc={completed.returncode}; "
            f"stderr={completed.stderr[-1000:]!r}"
        ) from exc
    return completed.returncode, payload


code, probe = run_probe(["probe-userns"])
assert code in (0, 2), (code, probe)
assert probe.get("state") in ("available", "unavailable"), probe
assert isinstance(probe.get("child_reaped"), bool), probe
assert isinstance(probe.get("uid_map_verified"), bool), probe
assert isinstance(probe.get("gid_map_verified"), bool), probe
assert isinstance(probe.get("verified"), bool), probe
if probe["state"] == "available":
    assert code == 0, probe
    assert probe["uid_map_verified"] and probe["gid_map_verified"], probe
    assert probe["child_reaped"] and probe["verified"], probe
else:
    assert code == 2 and not probe["verified"], probe

# Even successful namespace evidence is only one prerequisite. It must never
# be interpreted as a workload execution permit.
code, report = run_probe(["preflight-active-userns"])
assert code == 2, (code, report)
assert report.get("execution_permitted") is False, report
assert report.get("status") != "available" or report.get("execution_permitted") is False
checks = report.get("checks")
assert isinstance(checks, list) and checks, report
userns = [item for item in checks if item.get("name") == "user_namespace_active_probe"]
reaped = [item for item in checks if item.get("name") == "user_namespace_probe_child_reaped"]
assert len(userns) == 1 and len(reaped) == 1, report
assert userns[0].get("state") in ("available", "unavailable", "error"), report
assert reaped[0].get("state") in ("available", "error"), report
print(
    "PASS: live disposable user-namespace probe; "
    f"probe_state={probe['state']} reason={probe.get('reason_code')}; "
    "active preflight never authorizes execution"
)
