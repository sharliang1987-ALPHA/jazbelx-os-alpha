"""Single entry point for ALPHA native component planning.

Runs static validation, exact dependency resolution, compatibility analysis and
reverse-impact analysis. It produces a signed-by-hash planning dossier only:
no toolchain invocation, build, test execution, install, activation, or grants.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from alpha_component_validate import validate_component, ComponentValidationError
from alpha_component_dependencies import resolve_dependencies, DependencyResolutionError
from alpha_component_compatibility import analyze_compatibility, CompatibilityError
from alpha_component_impact import analyze_impact, ImpactAnalysisError


class OrchestrationError(ValueError):
    pass


def plan_component(*, component_dir: str | Path, components_root: str | Path,
                   registry_path: str | Path) -> dict:
    supplied = Path(component_dir).expanduser()
    root_arg = Path(components_root).expanduser()
    if supplied.is_symlink() or root_arg.is_symlink():
        raise OrchestrationError("Component and approved root paths must not be symbolic links.")
    if not supplied.is_absolute() or not root_arg.is_absolute():
        raise OrchestrationError("Component and approved root paths must be absolute.")
    project = supplied.resolve(strict=True)
    components = root_arg.resolve(strict=True)
    if not project.is_dir() or not components.is_dir():
        raise OrchestrationError("Component and approved root must be directories.")
    try:
        project.relative_to(components)
    except ValueError as exc:
        raise OrchestrationError("Component is outside the approved components root.") from exc

    try:
        validation = validate_component(project)
        resolution = resolve_dependencies(
            project, components_root=components, registry_path=registry_path
        )
        compatibility = analyze_compatibility(
            project, components_root=components, registry_path=registry_path
        )
        impact = analyze_impact(
            components_root=components,
            registry_path=registry_path,
            component_id=validation.component_id,
            version=validation.version,
        )
    except (ComponentValidationError, DependencyResolutionError,
            CompatibilityError, ImpactAnalysisError, OSError, ValueError) as exc:
        raise OrchestrationError(
            "Component planning stopped because a validation, dependency, compatibility, "
            "or impact stage failed. No build was started."
        ) from exc

    if compatibility["status"] == "INCOMPATIBLE":
        raise OrchestrationError("Component graph is statically incompatible; build planning is blocked.")

    dossier = {
        "schema_version": 1,
        "status": "STATIC_PLAN_READY",
        "component": {
            "component_id": validation.component_id,
            "name": validation.name,
            "version": validation.version,
            "kind": validation.kind,
            "api_version": validation.api_version,
            "source_files": validation.source_files,
            "source_bytes": validation.source_bytes,
            "source_sha256": next(
                item["source_sha256"] for item in resolution["build_order"]
                if item["component_id"] == validation.component_id
                and item["version"] == validation.version
            ),
        },
        "dependency_resolution": {
            "status": resolution["status"],
            "component_count": resolution["component_count"],
            "build_order": resolution["build_order"],
            "lock_sha256": resolution["lock_sha256"],
        },
        "compatibility": {
            "status": compatibility["status"],
            "diagnostics": compatibility["diagnostics"],
            "report_sha256": compatibility["report_sha256"],
        },
        "impact": {
            "direct_dependents": impact["direct_dependents"],
            "transitive_dependents": impact["transitive_dependents"],
            "review_order": impact["review_order"],
            "impact_count": impact["impact_count"],
            "report_sha256": impact["report_sha256"],
        },
        "decision": {
            "build_request_allowed": False,
            "build_execution_authorized": False,
            "tests_executed": False,
            "installation_allowed": False,
            "activation_allowed": False,
            "permissions_granted": False,
            "component_code_executed": False,
            "reason": "Static planning is not build authorization; native isolated build backend is not verified.",
        },
    }
    canonical = json.dumps(
        dossier, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    dossier["dossier_sha256"] = hashlib.sha256(canonical).hexdigest()
    return dossier


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create a unified static development dossier for an ALPHA component."
    )
    parser.add_argument("component_dir")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        dossier = plan_component(
            component_dir=args.component_dir,
            components_root=args.components_root,
            registry_path=args.registry,
        )
    except (OrchestrationError, OSError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(dossier, ensure_ascii=False, indent=2)
    if args.output:
        target = Path(args.output).expanduser()
        if not target.is_absolute() or target.is_symlink():
            parser.error("Output must be an absolute non-symbolic-link path.")
        target.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    print("STATIC_PLAN_READY only: no compiler, tests, install, activation, execution, or permission grants.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
