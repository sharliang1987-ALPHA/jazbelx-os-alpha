"""Static compatibility analysis for a resolved ALPHA component graph.

This is a conservative metadata check. It does not load native code, prove ABI
binary compatibility, grant permissions, build, install, or activate components.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import tomllib
from pathlib import Path

from alpha_component_dependencies import (
    DependencyResolutionError,
    resolve_dependencies,
)
from alpha_component_validate import validate_component

PERMISSION_EFFECT = {
    "filesystem.read": "read",
    "filesystem.write": "write",
    "network.connect": "network",
    "network.listen": "network",
    "process.spawn": "process",
    "system.service": "system",
}


class CompatibilityError(ValueError):
    pass


def analyze_compatibility(
    component_dir: str | Path,
    *,
    components_root: str | Path,
    registry_path: str | Path,
) -> dict:
    root = Path(component_dir).expanduser().resolve(strict=True)
    components = Path(components_root).expanduser().resolve(strict=True)
    try:
        root.relative_to(components)
    except ValueError as exc:
        raise CompatibilityError("Root component is outside the approved components root.") from exc

    try:
        resolution = resolve_dependencies(
            root,
            components_root=components,
            registry_path=registry_path,
        )
    except (DependencyResolutionError, OSError, ValueError) as exc:
        raise CompatibilityError(f"Dependency graph cannot be resolved: {exc}") from exc

    diagnostics: list[dict] = []
    component_summaries: list[dict] = []
    all_effects: set[str] = set()
    all_permissions: set[str] = set()

    for item in resolution["build_order"]:
        relative = Path(item["relative_path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise CompatibilityError("Resolved component contains an unsafe relative path.")
        project = (components / relative).resolve(strict=True)
        try:
            project.relative_to(components)
        except ValueError as exc:
            raise CompatibilityError("Resolved component path escapes approved components root.") from exc

        report = validate_component(project)
        if report.component_id != item["component_id"] or report.version != item["version"]:
            raise CompatibilityError("Component identity changed after dependency resolution.")
        if report.api_version != item["api_version"]:
            diagnostics.append({
                "severity": "error",
                "code": "ABI_API_VERSION_MISMATCH",
                "component_id": report.component_id,
                "message": "Component API version differs from the resolved dependency lock.",
            })

        required_effects = {
            PERMISSION_EFFECT[permission]
            for permission in report.requested_permissions
        }
        declared_effects = set(report.declared_effects)
        missing_effects = sorted(required_effects - declared_effects)
        if missing_effects:
            diagnostics.append({
                "severity": "error",
                "code": "PERMISSION_EFFECT_NOT_DECLARED",
                "component_id": report.component_id,
                "details": missing_effects,
                "message": "Requested permissions require effects absent from the component declaration.",
            })

        unused_effects = sorted(declared_effects - required_effects)
        if unused_effects:
            diagnostics.append({
                "severity": "warning",
                "code": "EFFECT_WITHOUT_PERMISSION",
                "component_id": report.component_id,
                "details": unused_effects,
                "message": "Declared effects have no corresponding requested permission; review least-privilege declarations.",
            })

        all_effects.update(declared_effects)
        all_permissions.update(report.requested_permissions)
        component_summaries.append({
            "component_id": report.component_id,
            "version": report.version,
            "api_version": report.api_version,
            "kind": report.kind,
            "requested_permissions": sorted(report.requested_permissions),
            "declared_effects": sorted(declared_effects),
            "source_sha256": item["source_sha256"],
        })

    errors = [d for d in diagnostics if d["severity"] == "error"]
    warnings = [d for d in diagnostics if d["severity"] == "warning"]
    status = "INCOMPATIBLE" if errors else ("COMPATIBLE_WITH_WARNINGS" if warnings else "COMPATIBLE")
    report = {
        "schema_version": 1,
        "status": status,
        "root_component": resolution["root_component"],
        "component_count": len(component_summaries),
        "components": component_summaries,
        "aggregate": {
            "requested_permissions": sorted(all_permissions),
            "declared_effects": sorted(all_effects),
        },
        "diagnostics": diagnostics,
        "limitations": [
            "API version equality is a declared contract check, not proof of binary ABI compatibility.",
            "No compiler, target triple, symbol, layout, or runtime integration compatibility is proven.",
            "No permission is granted and no component code is loaded or executed.",
        ],
        "build_executed": False,
        "permissions_granted": False,
        "activation_performed": False,
    }
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":")).encode("utf-8")
    report["report_sha256"] = hashlib.sha256(canonical).hexdigest()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze static ALPHA component graph compatibility.")
    parser.add_argument("component_dir")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        result = analyze_compatibility(
            args.component_dir,
            components_root=args.components_root,
            registry_path=args.registry,
        )
    except (CompatibilityError, OSError, ValueError) as exc:
        parser.error(str(exc))
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output + "\n", encoding="utf-8")
    print(output)
    print("Static analysis only: no build, load, execution, installation, activation, or permission grant.")
    return 0 if result["status"] != "INCOMPATIBLE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
