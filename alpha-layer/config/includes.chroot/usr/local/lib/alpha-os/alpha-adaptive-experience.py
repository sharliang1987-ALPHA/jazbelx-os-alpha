#!/usr/bin/env python3
"""ALPHA OS adaptive experience policy engine (stdlib only).

Consumes normalized display/input capabilities and emits layout tokens.
It does not inspect hardware, change display settings, or launch UI processes.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

SCHEMA_VERSION = 1
VALID_ORIENTATIONS = {"portrait", "landscape", "square", "unknown"}
VALID_INPUTS = {"touch", "pointer", "keyboard", "stylus", "voice"}


def _positive_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"{name} must be a positive number")
    return float(value)


def evaluate(document: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise ValueError("input must be a JSON object")
    display = document.get("display")
    if not isinstance(display, dict):
        raise ValueError("display object is required")

    width_dp = _positive_number(display.get("width_dp"), "display.width_dp")
    height_dp = _positive_number(display.get("height_dp"), "display.height_dp")
    orientation = display.get("orientation", "unknown")
    if orientation not in VALID_ORIENTATIONS:
        raise ValueError("unsupported display.orientation")

    raw_inputs = document.get("input_methods", [])
    if not isinstance(raw_inputs, list) or any(not isinstance(x, str) for x in raw_inputs):
        raise ValueError("input_methods must be an array of strings")
    if len(set(raw_inputs)) != len(raw_inputs) or any(x not in VALID_INPUTS for x in raw_inputs):
        raise ValueError("input_methods contains duplicates or unsupported values")
    inputs = set(raw_inputs)

    # Width is expressed in density-independent pixels by the platform adapter.
    # Unknown/invalid metrics fail closed to a conservative handheld layout.
    if width_dp < 600:
        mode = "handheld"
    elif width_dp < 1024:
        mode = "tablet"
    else:
        mode = "desktop"

    has_touch = "touch" in inputs
    has_pointer = "pointer" in inputs
    has_keyboard = "keyboard" in inputs
    if mode == "desktop" and has_touch and not has_pointer and not has_keyboard:
        mode = "tablet"

    if mode == "handheld":
        navigation = "bottom"
        columns = 1
        side_rail = False
        windowing = "single-task"
        density = "comfortable"
        primary_actions = "bottom-or-contextual"
    elif mode == "tablet":
        navigation = "rail"
        columns = 2 if width_dp >= 720 else 1
        side_rail = True
        windowing = "two-pane"
        density = "comfortable"
        primary_actions = "contextual-toolbar"
    else:
        navigation = "sidebar"
        columns = 3
        side_rail = True
        windowing = "multi-window"
        density = "compact"
        primary_actions = "persistent-toolbar"

    if orientation == "portrait" and mode == "tablet":
        columns = 1
        windowing = "adaptive-pane"
    elif orientation == "landscape" and mode == "handheld":
        windowing = "single-task-landscape"

    return {
        "product": "ALPHA OS",
        "schema_version": SCHEMA_VERSION,
        "decision_scope": "presentation-only",
        "mode": mode,
        "display": {
            "width_dp": int(width_dp),
            "height_dp": int(height_dp),
            "orientation": orientation,
        },
        "input_capabilities": {
            "touch": has_touch,
            "pointer": has_pointer,
            "keyboard": has_keyboard,
            "stylus": "stylus" in inputs,
            "voice": "voice" in inputs,
        },
        "layout": {
            "navigation": navigation,
            "content_columns": columns,
            "side_rail": side_rail,
            "windowing": windowing,
            "density": density,
            "primary_actions": primary_actions,
            "safe_area_aware": True,
            "supports_reflow": True,
        },
        "safety": {
            "hardware_modified": False,
            "display_settings_modified": False,
            "applications_launched": False,
            "permissions_changed": False,
        },
        "limitations": [
            "Requires a trusted platform adapter to provide width_dp, height_dp and input methods.",
            "This policy selects layout tokens; it does not render UI or certify hardware compatibility.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", help="JSON file; defaults to stdin")
    args = parser.parse_args()
    try:
        if args.input:
            with open(args.input, "r", encoding="utf-8") as stream:
                document = json.load(stream)
        else:
            document = json.load(sys.stdin)
        print(json.dumps(evaluate(document), ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"error": str(exc), "decision_scope": "none"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
