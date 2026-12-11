#!/usr/bin/env python3
"""Translate ALPHA Experience policy into a stable, renderer-neutral shell layout.

This module defines the shared shell composition contract. It does not draw
widgets, move windows, launch applications, or change system configuration.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

MODES = {"handheld", "tablet", "desktop"}
NAVIGATION = {"handheld": "bottom-navigation", "tablet": "navigation-rail", "desktop": "sidebar"}
PANEL = {
    "handheld": {"edge": "bottom", "orientation": "horizontal", "extent_dp": 48},
    "tablet": {"edge": "left", "orientation": "vertical", "extent_dp": 64},
    "desktop": {"edge": "bottom", "orientation": "horizontal", "extent_dp": 42},
}


def compose(adaptive: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(adaptive, dict) or adaptive.get("product") != "ALPHA OS":
        raise ValueError("a valid ALPHA OS adaptive policy is required")
    if adaptive.get("schema_version") != 1 or adaptive.get("decision_scope") != "presentation-only":
        raise ValueError("unsupported adaptive policy contract")
    mode = adaptive.get("mode")
    if mode not in MODES:
        raise ValueError("adaptive mode is missing or unsupported")
    layout = adaptive.get("layout")
    if not isinstance(layout, dict):
        raise ValueError("adaptive layout tokens are required")
    columns = layout.get("content_columns")
    if isinstance(columns, bool) or not isinstance(columns, int) or columns not in (1, 2, 3):
        raise ValueError("content_columns must be 1, 2 or 3")
    expected_navigation = {"handheld": "bottom", "tablet": "rail", "desktop": "sidebar"}[mode]
    if layout.get("navigation") != expected_navigation:
        raise ValueError("navigation token conflicts with adaptive mode")

    if mode == "handheld":
        regions = ["primary-content"]
        app_chrome = "compact"
        interaction = "single-task"
        actions = "bottom-or-contextual"
    elif mode == "tablet":
        regions = ["navigation-rail", "primary-content"]
        if columns > 1:
            regions.append("secondary-content")
        app_chrome = "adaptive"
        interaction = "two-pane" if columns > 1 else "single-pane"
        actions = "contextual-toolbar"
    else:
        regions = ["sidebar", "primary-content", "context-panel"]
        app_chrome = "expanded"
        interaction = "multi-window"
        actions = "persistent-toolbar"

    return {
        "product": "ALPHA OS",
        "contract": "alpha-shell-layout",
        "schema_version": 1,
        "status": "layout-composed-renderer-integration-pending",
        "mode": mode,
        "navigation": NAVIGATION[mode],
        "panel": PANEL[mode],
        "content": {
            "columns": columns,
            "regions": regions,
            "windowing": layout.get("windowing"),
            "density": layout.get("density"),
        },
        "application_chrome": app_chrome,
        "interaction_model": interaction,
        "primary_actions": actions,
        "state_continuity": {
            "preserve_navigation_state": True,
            "preserve_form_state": True,
            "preserve_scroll_position": True,
            "recompose_on_viewport_change": True,
        },
        "accessibility": {
            "respect_system_text_scale": True,
            "respect_safe_areas": bool(layout.get("safe_area_aware", False)),
            "minimum_touch_target_dp": 44,
            "never_hide_primary_action": True,
        },
        "safety": {
            "presentation_only": True,
            "moves_windows": False,
            "changes_display_settings": False,
            "changes_permissions": False,
            "launches_applications": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", help="JSON input file; defaults to stdin")
    args = parser.parse_args()
    try:
        if args.input:
            with open(args.input, "r", encoding="utf-8") as stream:
                source = json.load(stream)
        else:
            source = json.load(sys.stdin)
        print(json.dumps(compose(source), ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"error": str(exc), "decision_scope": "none"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
