#!/usr/bin/env python3
"""Read-only X11 platform adapter for the shared ALPHA adaptive experience contract.

Queries the active X11 display and input devices. It never changes X settings,
launches applications, reads device files, or requires elevated privileges.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from typing import Any

MODE_RE = re.compile(r"^\\s*(\\S+) connected(?: primary)?\\s+(\\d+)x(\\d+)\\+")
DPI_RE = re.compile(r"^Xft\\.dpi:\\s*([0-9]+(?:\\.[0-9]+)?)$", re.MULTILINE)


def _query(argv: list[str], timeout: float = 3.0) -> str:
    result = subprocess.run(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, timeout=timeout, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{argv[0]} query failed")
    return result.stdout


def parse_display(xrandr_output: str, xrdb_output: str) -> dict[str, Any]:
    match = next((m for line in xrandr_output.splitlines()
                  if (m := MODE_RE.match(line))), None)
    if not match:
        raise ValueError("No connected X11 display with an active mode was found")
    width_px, height_px = int(match.group(2)), int(match.group(3))
    dpi_match = DPI_RE.search(xrdb_output)
    dpi = float(dpi_match.group(1)) if dpi_match else 96.0
    if width_px <= 0 or height_px <= 0 or not 36.0 <= dpi <= 480.0:
        raise ValueError("Display geometry or Xft.dpi is outside the accepted range")
    # Xft.dpi is the X11 logical scaling hint. Missing value uses the
    # conventional 96-DPI baseline and is explicitly marked as estimated.
    scale_source = "xft-dpi" if dpi_match else "default-96dpi"
    width_dp = round(width_px * 96.0 / dpi)
    height_dp = round(height_px * 96.0 / dpi)
    orientation = ("landscape" if width_dp > height_dp else
                   "portrait" if height_dp > width_dp else "square")
    return {
        "width_dp": width_dp, "height_dp": height_dp,
        "orientation": orientation,
        "source": "xrandr+xrdb", "scale_source": scale_source,
        "pixel_size": {"width": width_px, "height": height_px},
        "dpi": dpi,
    }


def parse_inputs(xinput_output: str) -> list[str]:
    inputs: set[str] = set()
    for line in xinput_output.splitlines():
        lower = line.lower()
        if "[slave  pointer" in lower or "[master pointer" in lower:
            if any(token in lower for token in ("touchscreen", "touch screen", "touchpad", "touch panel")):
                inputs.add("touch")
            else:
                inputs.add("pointer")
        if "[slave  keyboard" in lower or "[master keyboard" in lower:
            inputs.add("keyboard")
    return sorted(inputs)


def collect() -> dict[str, Any]:
    display = parse_display(_query(["xrandr", "--current", "--query"]),
                            _query(["xrdb", "-query"]))
    inputs = parse_inputs(_query(["xinput", "list", "--short"]))
    return {
        "product": "ALPHA OS",
        "adapter": "x11-desktop",
        "schema_version": 1,
        "display": {k: display[k] for k in ("width_dp", "height_dp", "orientation")},
        "display_evidence": {k: v for k, v in display.items()
                             if k not in {"width_dp", "height_dp", "orientation"}},
        "input_methods": inputs,
        "confidence": {
            "display": "estimated" if display["scale_source"] == "default-96dpi" else "reported",
            "input_methods": "reported-by-xinput",
        },
        "decision_scope": "read-only-capability-detection",
        "safety": {
            "display_settings_modified": False,
            "input_devices_modified": False,
            "applications_launched": False,
            "privileges_escalated": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit normalized JSON")
    parser.parse_args()
    try:
        print(json.dumps(collect(), ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"error": str(exc), "decision_scope": "none"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
