"""Fail-closed coordinator joining the existing Component SDK and BUILD ENGINE.

This is an orchestration layer, not a second factory, build engine, or isolation
runtime. It creates and statically plans a component through the SDK, then
submits that exact registered source tree to the existing build adapter.
Execution remains blocked unless the existing BUILD ENGINE reports its required
verified toolchain and isolation prerequisites.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from alpha_component_development import develop_from_request, DevelopmentError
from alpha_component_build import (
    prepare_build,
    ComponentBuildError,
    EngineError,
    BuildRegistryError,
)
from alpha_component_validate import ComponentValidationError
from alpha_component_registry import RegistryError as ComponentRegistryError


class SelfDevelopmentError(RuntimeError):
    """The coordinated development cycle could not be completed safely."""


def run_development_cycle(
    *,
    request_path: str | Path,
    components_root: str | Path,
    registry_path: str | Path,
    workspace_root: str | Path,
    toolchain_registry: str | Path,
) -> dict[str, Any]:
    """Create, validate, register, plan, and request a build for one component.

    The SDK owns component creation and static planning. BUILD ENGINE owns build
    admission and execution policy. This coordinator never invokes a compiler,
    grants permissions, installs, activates, or loads component code.
    """
    development = develop_from_request(
        request_path=request_path,
        components_root=components_root,
        registry_path=registry_path,
    )
    component = development.get("component")
    if not isinstance(component, dict):
        raise SelfDevelopmentError("Component SDK returned no component record.")
    component_dir = component.get("directory")
    if not isinstance(component_dir, str) or not component_dir:
        raise SelfDevelopmentError("Component SDK returned no component directory.")

    # Do not continue if the SDK did not produce its documented static-plan state.
    if development.get("status") != "COMPONENT_CREATED_STATIC_PLAN_READY":
        raise SelfDevelopmentError("Component SDK did not reach STATIC_PLAN_READY.")

    try:
        build = prepare_build(
            component_dir=component_dir,
            components_root=components_root,
            registry_path=registry_path,
            workspace_root=workspace_root,
            toolchain_registry=toolchain_registry,
        )
    except (ComponentBuildError, EngineError, BuildRegistryError, ComponentValidationError, ComponentRegistryError, OSError, ValueError) as exc:
        build = {
            "status": "BLOCKED",
            "reason_code": "BUILD_ADAPTER_REJECTED",
            "detail": str(exc),
            "build_executed": False,
            "host_fallback": False,
        }

    build_status = build.get("status")
    if build_status == "BLOCKED":
        status = "COMPONENT_CREATED_BUILD_BLOCKED"
    else:
        # The current adapter has no successful build path. Never infer success
        # from an unknown future response without a verified artifact contract.
        status = "BUILD_RESULT_REQUIRES_VERIFICATION"

    return {
        "schema_version": 1,
        "kernel": "alpha-self-development",
        "status": status,
        "component": {
            "component_id": component.get("component_id"),
            "version": component.get("version"),
            "directory": component_dir,
            "source_sha256": component.get("source_sha256"),
        },
        "development": {
            "status": development.get("status"),
            "request_sha256": development.get("request_sha256"),
            "dossier_sha256": (development.get("dossier") or {}).get("dossier_sha256"),
            "actions_performed": development.get("actions_performed", []),
            "actions_not_performed": development.get("actions_not_performed", []),
        },
        "build": build,
        "safety": {
            "build_executed": bool(build.get("build_executed", False)),
            "host_fallback": bool(build.get("host_fallback", False)),
            "tests_executed": False,
            "component_installed": False,
            "component_activated": False,
            "permissions_granted": False,
            "component_code_loaded": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Coordinate the existing ALPHA Component SDK and BUILD ENGINE."
    )
    parser.add_argument("request_path")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--workspace-root", required=True)
    parser.add_argument(
        "--toolchain-registry",
        default=str(Path(__file__).resolve().parents[1] / "build-engine" / "toolchains.toml"),
    )
    args = parser.parse_args()
    try:
        result = run_development_cycle(
            request_path=args.request_path,
            components_root=args.components_root,
            registry_path=args.registry,
            workspace_root=args.workspace_root,
            toolchain_registry=args.toolchain_registry,
        )
    except (DevelopmentError, SelfDevelopmentError, OSError, ValueError) as exc:
        result = {
            "schema_version": 1,
            "kernel": "alpha-self-development",
            "status": "REJECTED",
            "reason": str(exc),
            "safety": {
                "build_executed": False,
                "host_fallback": False,
                "component_installed": False,
                "component_activated": False,
                "permissions_granted": False,
                "component_code_loaded": False,
            },
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "COMPONENT_CREATED_BUILD_BLOCKED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
