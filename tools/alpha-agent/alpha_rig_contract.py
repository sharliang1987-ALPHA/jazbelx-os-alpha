"""Strict validation for ALPHA digital-human rig profiles.

A valid profile describes controls and mappings; it does not prove that a
Blender mesh, skeleton, or exported model exists or deforms correctly.
"""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any


class RigContractError(ValueError):
    """Raised when a rig profile violates the ALPHA v0.1 contract."""


_REQUIRED_CONTROLS = {
    "jaw_open",
    "mouth_funnel", "mouth_pucker",
    "mouth_smile_left", "mouth_smile_right",
    "mouth_frown_left", "mouth_frown_right",
    "lip_upper_raise", "lip_lower_depress",
    "eye_blink_left", "eye_blink_right",
    "eye_aim_horizontal", "eye_aim_vertical",
    "brow_inner_raise_left", "brow_inner_raise_right",
    "brow_outer_raise_left", "brow_outer_raise_right",
    "brow_lower_left", "brow_lower_right",
    "cheek_raise_left", "cheek_raise_right",
    "head_yaw", "head_pitch", "head_roll",
}
_REQUIRED_VISEMES = {
    "sil", "PP", "FF", "TH", "DD", "kk", "CH", "SS", "nn", "RR",
    "aa", "E", "I", "O", "U",
}
_REQUIRED_EXPRESSIONS = {
    "neutral", "warm", "focused", "concerned", "curious", "joyful", "surprised",
}
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_ID_RE = re.compile(r"^[A-Za-z0-9._:-]+$")


def _safe_relative_asset(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 240:
        raise RigContractError(f"{label} must be a non-empty relative asset path")
    path = Path(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise RigContractError(f"{label} must not escape the model asset directory")
    if "\\" in value or ":" in value:
        raise RigContractError(f"{label} contains an unsupported path character")
    return value


def validate_rig_profile(data: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a decoded rig profile and return a shallow normalized copy."""
    if not isinstance(data, Mapping):
        raise RigContractError("rig profile root must be an object")
    expected_top = {"schema_version", "rig_id", "asset", "controls", "visemes", "expressions"}
    if set(data) != expected_top:
        raise RigContractError("rig profile has missing or unknown top-level fields")
    if data["schema_version"] != "0.1":
        raise RigContractError("unsupported rig profile schema version")
    rig_id = data["rig_id"]
    if not isinstance(rig_id, str) or not _ID_RE.fullmatch(rig_id) or len(rig_id) > 96:
        raise RigContractError("invalid rig_id")

    asset = data["asset"]
    if not isinstance(asset, Mapping) or set(asset) != {"mesh", "skeleton"}:
        raise RigContractError("asset must contain exactly mesh and skeleton paths")
    mesh = _safe_relative_asset(asset["mesh"], "asset.mesh")
    skeleton = _safe_relative_asset(asset["skeleton"], "asset.skeleton")
    if mesh == skeleton:
        raise RigContractError("mesh and skeleton source paths must be distinct")

    controls = data["controls"]
    if not isinstance(controls, list) or not 20 <= len(controls) <= 256:
        raise RigContractError("controls must contain between 20 and 256 entries")
    control_by_name: dict[str, dict[str, Any]] = {}
    for index, control in enumerate(controls):
        if not isinstance(control, Mapping) or set(control) != {"name", "kind", "min", "max"}:
            raise RigContractError(f"control {index} has an invalid shape")
        name, kind = control["name"], control["kind"]
        if not isinstance(name, str) or len(name) > 64 or not _NAME_RE.fullmatch(name):
            raise RigContractError(f"control {index} has an invalid name")
        if name in control_by_name:
            raise RigContractError(f"duplicate control name: {name}")
        if kind not in {"blendshape", "bone", "parameter"}:
            raise RigContractError(f"unsupported control kind for {name}")
        low, high = control["min"], control["max"]
        if (isinstance(low, bool) or isinstance(high, bool)
                or not isinstance(low, (int, float)) or not isinstance(high, (int, float))
                or not math.isfinite(low) or not math.isfinite(high) or low >= high):
            raise RigContractError(f"invalid finite range for control {name}")
        if low < -10 or high > 10:
            raise RigContractError(f"control range is unbounded for ALPHA v0.1: {name}")
        control_by_name[name] = dict(control)

    missing = _REQUIRED_CONTROLS - set(control_by_name)
    if missing:
        raise RigContractError("missing required facial controls: " + ", ".join(sorted(missing)))

    visemes = data["visemes"]
    if not isinstance(visemes, Mapping) or set(visemes) != _REQUIRED_VISEMES:
        raise RigContractError("viseme map must define exactly the v0.1 viseme vocabulary")
    expressions = data["expressions"]
    if not isinstance(expressions, Mapping) or set(expressions) != _REQUIRED_EXPRESSIONS:
        raise RigContractError("expression map must define exactly the v0.1 emotion vocabulary")

    for group_name, group in (("visemes", visemes), ("expressions", expressions)):
        for label, names in group.items():
            if not isinstance(names, list) or len(names) > 32:
                raise RigContractError(f"{group_name}.{label} must be a list of at most 32 controls")
            if any(not isinstance(name, str) for name in names):
                raise RigContractError(f"{group_name}.{label} contains a non-string control")
            if len(names) != len(set(names)):
                raise RigContractError(f"{group_name}.{label} contains duplicate controls")
            for name in names:
                control = control_by_name.get(name)
                if control is None:
                    raise RigContractError(f"{group_name}.{label} references unknown control {name}")
                if control["kind"] != "blendshape":
                    raise RigContractError(f"{group_name}.{label} must reference blendshape controls only")

    if not visemes["sil"]:
        raise RigContractError("sil viseme must map to at least one neutral mouth control")
    if not expressions["neutral"]:
        raise RigContractError("neutral expression must map to at least one control")

    return {
        "schema_version": "0.1",
        "rig_id": rig_id,
        "asset": {"mesh": mesh, "skeleton": skeleton},
        "controls": tuple(control_by_name.values()),
        "visemes": {key: tuple(value) for key, value in visemes.items()},
        "expressions": {key: tuple(value) for key, value in expressions.items()},
    }


def load_rig_profile(path: str | Path) -> dict[str, Any]:
    """Load and validate JSON without resolving paths or loading model assets."""
    import json

    profile_path = Path(path)
    if profile_path.is_symlink() or not profile_path.is_file():
        raise RigContractError("rig profile must be a regular, non-symlink file")
    try:
        data = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RigContractError("rig profile could not be decoded as JSON") from exc
    return validate_rig_profile(data)
