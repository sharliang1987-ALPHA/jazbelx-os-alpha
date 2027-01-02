""""Fail-closed coordinator joining ALPHA capability planning, Component SDK and BUILD ENGINE."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

BUILD_ENGINE = Path(__file__).resolve().parents[1] / "build-engine"
if str(BUILD_ENGINE) not in sys.path:
    sys.path.insert(0, str(BUILD_ENGINE))

from alpha_component_development import develop_from_request, DevelopmentError
from alpha_component_request import load_request
from alpha_development_specification import create_development_specification
from alpha_component_build import prepare_build, ComponentBuildError, EngineError, BuildRegistryError
from alpha_component_validate import ComponentValidationError
from alpha_component_registry import RegistryError as ComponentRegistryError
from alpha_evidence_registry import register_component_design_evidence, EvidenceRegistryError
from alpha_build_engine.capability_catalog import load_capability_catalog
from alpha_build_engine.development_planner import create_development_plan
from alpha_build_engine.toolchain_inventory import inspect_toolchains


class SelfDevelopmentError(RuntimeError):
    """The coordinated development cycle could not be completed safely."""


def prepare_development_plan(*, request_path: str | Path,
                             toolchain_registry: str | Path,
                             capability_catalog: str | Path | None = None) -> dict[str, Any]:
    """Validate, specify and plan before any component filesystem mutation."""
    request = load_request(request_path)
    catalog_path = Path(capability_catalog) if capability_catalog is not None else BUILD_ENGINE / "development-capabilities.toml"
    catalog = load_capability_catalog(catalog_path)
    inventory = inspect_toolchains(toolchain_registry)
    plan = create_development_plan(request, catalog, inventory)
    plan["technical_specification"] = create_development_specification(request)
    return plan


def run_development_cycle(*, request_path: str | Path, components_root: str | Path,
                          registry_path: str | Path, workspace_root: str | Path,
                          toolchain_registry: str | Path,
                          capability_catalog: str | Path | None = None,
                          evidence_registry_path: str | Path | None = None,
                          validated_design_path: str | Path | None = None) -> dict[str, Any]:
    """Specify and plan first, create/register the component, optionally record explicit design evidence, then request a fail-closed build."""
    if (evidence_registry_path is None) != (validated_design_path is None):
        raise SelfDevelopmentError("Evidence registry and validated design paths must be supplied together.")
    development_plan = prepare_development_plan(
        request_path=request_path,
        toolchain_registry=toolchain_registry,
        capability_catalog=capability_catalog,
    )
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
    if development.get("status") != "COMPONENT_CREATED_STATIC_PLAN_READY":
        raise SelfDevelopmentError("Component SDK did not reach STATIC_PLAN_READY.")

    evidence: dict[str, Any] = {"status": "NOT_REQUESTED", "registered": False}
    if evidence_registry_path is not None and validated_design_path is not None:
        try:
            record = register_component_design_evidence(
                component_dir=component_dir,
                components_root=components_root,
                component_registry_path=registry_path,
                evidence_registry_path=evidence_registry_path,
                validated_design_path=validated_design_path,
            )
            evidence = {
                "status": "DESIGN_EVIDENCE_REGISTERED",
                "registered": True,
                "evidence_id": record["evidence_id"],
                "evidence_type": record["evidence_type"],
                "execution_status": record["execution_status"],
                "runtime_behavior_verified": record["runtime_behavior_verified"],
                "coverage_established": record["coverage_established"],
                "approval_status": record["approval_status"],
            }
        except (EvidenceRegistryError, OSError, ValueError) as exc:
            evidence = {
                "status": "EVIDENCE_REGISTRATION_BLOCKED",
                "registered": False,
                "reason": str(exc),
            }

    try:
        build = prepare_build(
            component_dir=component_dir, components_root=components_root,
            registry_path=registry_path, workspace_root=workspace_root,
            toolchain_registry=toolchain_registry,
        )
    except (ComponentBuildError, EngineError, BuildRegistryError, ComponentValidationError,
            ComponentRegistryError, OSError, ValueError) as exc:
        build = {"status": "BLOCKED", "reason_code": "BUILD_ADAPTER_REJECTED",
                 "detail": str(exc), "build_executed": False, "host_fallback": False}

    status = ("COMPONENT_CREATED_BUILD_BLOCKED" if build.get("status") == "BLOCKED"
              else "BUILD_RESULT_REQUIRES_VERIFICATION")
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
        "development_plan": development_plan,
        "development": {
            "status": development.get("status"),
            "request_sha256": development.get("request_sha256"),
            "dossier_sha256": (development.get("dossier") or {}).get("dossier_sha256"),
            "actions_performed": development.get("actions_performed", []),
            "actions_not_performed": development.get("actions_not_performed", []),
        },
        "build": build,
        "evidence": evidence,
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
    parser = argparse.ArgumentParser(description="Coordinate ALPHA specification, capability planning, Component SDK and BUILD ENGINE.")
    parser.add_argument("request_path")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--workspace-root", required=True)
    parser.add_argument("--toolchain-registry", default=str(BUILD_ENGINE / "toolchains.toml"))
    parser.add_argument("--capability-catalog", default=str(BUILD_ENGINE / "development-capabilities.toml"))
    parser.add_argument("--evidence-registry")
    parser.add_argument("--validated-design")
    args = parser.parse_args()
    try:
        result = run_development_cycle(
            request_path=args.request_path, components_root=args.components_root,
            registry_path=args.registry, workspace_root=args.workspace_root,
            toolchain_registry=args.toolchain_registry, capability_catalog=args.capability_catalog,
            evidence_registry_path=args.evidence_registry, validated_design_path=args.validated_design,
        )
    except (DevelopmentError, SelfDevelopmentError, OSError, ValueError) as exc:
        result = {
            "schema_version": 1, "kernel": "alpha-self-development", "status": "REJECTED",
            "reason": str(exc),
            "safety": {"build_executed": False, "host_fallback": False,
                       "component_installed": False, "component_activated": False,
                       "permissions_granted": False, "component_code_loaded": False},
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "COMPONENT_CREATED_BUILD_BLOCKED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
