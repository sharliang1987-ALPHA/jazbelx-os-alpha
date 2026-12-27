"""Validate a declarative request for a native ALPHA component.

This module converts a bounded JSON request into a normalized specification.
It does not generate source code, select arbitrary tools, grant permissions,
resolve external packages, build, test, install, activate, or execute anything.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


class ComponentRequestError(ValueError):
    pass


MAX_REQUEST_BYTES = 64 * 1024
MAX_FEATURES = 32
MAX_TEXT = 4000
MAX_DEPENDENCIES = 64
COMPONENT_ID_RE = re.compile(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*\Z")
PERMISSION_ALLOWLIST = {
    "filesystem.read",
    "filesystem.write",
    "network.connect",
    "process.spawn",
    "system.service",
}
EFFECT_ALLOWLIST = {
    "read",
    "write",
    "network",
    "process",
    "system",
}


def _text(value: Any, field: str, *, minimum: int = 1, maximum: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise ComponentRequestError(f"{field} must be a string.")
    normalized = value.strip()
    if not minimum <= len(normalized) <= maximum:
        raise ComponentRequestError(f"{field} length must be between {minimum} and {maximum}.")
    if "\x00" in normalized:
        raise ComponentRequestError(f"{field} contains a NUL character.")
    return normalized


def _string_list(value: Any, field: str, *, maximum: int) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise ComponentRequestError(f"{field} must be a list with at most {maximum} entries.")
    result = []
    seen = set()
    for item in value:
        normalized = _text(item, field, maximum=160)
        if normalized in seen:
            raise ComponentRequestError(f"{field} contains a duplicate entry.")
        seen.add(normalized)
        result.append(normalized)
    return sorted(result)


def normalize_request(payload: dict[str, Any]) -> dict:
    if not isinstance(payload, dict):
        raise ComponentRequestError("Request root must be a JSON object.")
    allowed = {
        "schema_version", "component_id", "name", "purpose", "kind",
        "language", "features", "dependencies", "requested_permissions",
        "declared_effects", "acceptance_criteria",
    }
    unknown = set(payload) - allowed
    missing = {"schema_version", "component_id", "name", "purpose", "features"} - set(payload)
    if unknown:
        raise ComponentRequestError(f"Unknown request fields: {', '.join(sorted(unknown))}")
    if missing:
        raise ComponentRequestError(f"Missing required fields: {', '.join(sorted(missing))}")
    if payload["schema_version"] != 1 or isinstance(payload["schema_version"], bool):
        raise ComponentRequestError("Only request schema_version 1 is supported.")

    component_id = _text(payload["component_id"], "component_id", maximum=128)
    if not COMPONENT_ID_RE.fullmatch(component_id):
        raise ComponentRequestError("component_id has an invalid format.")
    name = _text(payload["name"], "name", maximum=120)
    purpose = _text(payload["purpose"], "purpose", maximum=MAX_TEXT)
    kind = payload.get("kind", "rust-library")
    if kind != "rust-library":
        raise ComponentRequestError("Only rust-library components are supported by this SDK version.")
    language = payload.get("language", "rust")
    if language != "rust":
        raise ComponentRequestError("Only Rust source generation is in scope.")
    features = _string_list(payload["features"], "features", maximum=MAX_FEATURES)
    if not features:
        raise ComponentRequestError("At least one feature requirement is necessary.")

    dependencies = payload.get("dependencies", [])
    if not isinstance(dependencies, list) or len(dependencies) > MAX_DEPENDENCIES:
        raise ComponentRequestError("dependencies must be a bounded list.")
    normalized_dependencies = []
    seen_dependencies = set()
    for entry in dependencies:
        if not isinstance(entry, dict) or set(entry) != {"component_id", "version", "api_version"}:
            raise ComponentRequestError("Each dependency must contain exactly component_id, version and api_version.")
        dep_id = _text(entry["component_id"], "dependency.component_id", maximum=128)
        dep_version = _text(entry["version"], "dependency.version", maximum=64)
        api_version = _text(entry["api_version"], "dependency.api_version", maximum=32)
        if not re.fullmatch(r"(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?(?:\\+[0-9A-Za-z.-]+)?", dep_version):
            raise ComponentRequestError("Dependency version must use exact semantic version syntax.")
        if api_version != "1":
            raise ComponentRequestError("Only dependency API version 1 is supported.")
        if not COMPONENT_ID_RE.fullmatch(dep_id):
            raise ComponentRequestError("Dependency component_id has an invalid format.")
        key = (dep_id, dep_version, api_version)
        if key in seen_dependencies:
            raise ComponentRequestError("Duplicate dependency declaration.")
        seen_dependencies.add(key)
        normalized_dependencies.append({
            "component_id": dep_id,
            "version": dep_version,
            "api_version": api_version,
        })

    permissions = _string_list(payload.get("requested_permissions", []),
                               "requested_permissions", maximum=32)
    effects = _string_list(payload.get("declared_effects", []),
                           "declared_effects", maximum=32)
    forbidden_permissions = set(permissions) - PERMISSION_ALLOWLIST
    forbidden_effects = set(effects) - EFFECT_ALLOWLIST
    if forbidden_permissions:
        raise ComponentRequestError(
            "Unknown permission identifiers: " + ", ".join(sorted(forbidden_permissions))
        )
    if forbidden_effects:
        raise ComponentRequestError(
            "Unknown declared effects: " + ", ".join(sorted(forbidden_effects))
        )
    criteria = _string_list(payload.get("acceptance_criteria", []),
                            "acceptance_criteria", maximum=MAX_FEATURES)

    spec = {
        "schema_version": 1,
        "component": {
            "component_id": component_id,
            "name": name,
            "purpose": purpose,
            "kind": kind,
            "language": language,
        },
        "requirements": {
            "features": features,
            "acceptance_criteria": criteria,
        },
        "dependencies": sorted(
            normalized_dependencies,
            key=lambda d: (d["component_id"], d["version"], d["api_version"]),
        ),
        "security": {
            "requested_permissions": permissions,
            "declared_effects": effects,
            "permission_grants_performed": False,
        },
        "generation": {
            "source_generation_performed": False,
            "build_performed": False,
            "tests_executed": False,
            "installation_performed": False,
            "activation_performed": False,
            "code_executed": False,
        },
    }
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    spec["request_sha256"] = hashlib.sha256(canonical).hexdigest()
    return spec


def load_request(path: str | Path) -> dict:
    source = Path(path).expanduser()
    if source.is_symlink() or not source.is_file():
        raise ComponentRequestError("Request path must be a regular non-symlink file.")
    if source.stat().st_size > MAX_REQUEST_BYTES:
        raise ComponentRequestError("Request exceeds the maximum size.")
    try:
        raw = source.read_text(encoding="utf-8")
        payload = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ComponentRequestError("Request must be valid UTF-8 JSON.") from exc
    return normalize_request(payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a declarative ALPHA component request.")
    parser.add_argument("request_json")
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        spec = load_request(args.request_json)
    except (ComponentRequestError, OSError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(spec, ensure_ascii=False, indent=2)
    if args.output:
        target = Path(args.output).expanduser()
        if not target.is_absolute() or target.is_symlink():
            parser.error("Output must be an absolute non-symbolic-link path.")
        target.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    print("REQUEST_VALIDATED only: no source generation, build, tests, install, activation, execution, or grants.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
