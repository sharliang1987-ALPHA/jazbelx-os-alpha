"""Create a native component from a validated declarative request.

The coordinator uses the trusted local Rust template, records the normalized
request, applies only manifest fields supported by the SDK, generates the
template interface declarations, registers the source snapshot, and produces
the existing static planning dossier. It never builds or executes code.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

from alpha_component_request import load_request, ComponentRequestError
from alpha_component_new import create_component, ComponentCreationError
from alpha_component_interface_generator import generate_interface, InterfaceGenerationError
from alpha_component_type_generator import generate_types, TypeGenerationError
from alpha_component_operation_generator import generate_implementation, OperationGenerationError
from alpha_component_validate import validate_component, ComponentValidationError
from alpha_component_registry import register_component, RegistryError
from alpha_component_orchestrator import plan_component, OrchestrationError
from alpha_development_specification import create_development_specification
from alpha_generation_manifest import create_generation_manifest, GenerationManifestError
from alpha_acceptance_test_generator import generate_acceptance_test_plan, AcceptanceTestPlanError


class DevelopmentError(ValueError):
    pass


def _toml_array(values: list[str]) -> str:
    return "[" + ", ".join(json.dumps(value, ensure_ascii=False) for value in values) + "]"


def develop_from_request(*, request_path: str | Path, components_root: str | Path,
                         registry_path: str | Path) -> dict:
    request = load_request(request_path)
    component = request["component"]
    root_input = Path(components_root).expanduser()
    if not root_input.is_absolute() or root_input.is_symlink():
        raise DevelopmentError("Components root must be an absolute non-symbolic-link directory.")
    root = root_input.resolve(strict=True)
    if not root.is_dir():
        raise DevelopmentError("Components root must be a directory.")

    component_id = component["component_id"]
    folder = re.sub(r"[^a-z0-9]+", "-", component_id).strip("-")
    destination = root / folder
    if destination.exists() or destination.is_symlink():
        raise DevelopmentError("Destination already exists; refusing to overwrite.")

    created = False
    registered = False
    try:
        project = create_component(
            destination,
            component_id=component_id,
            name=component["name"],
        )
        created = True

        manifest_path = project / "component.toml"
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise DevelopmentError("Generated component manifest is missing or unsafe.")
        manifest = manifest_path.read_text(encoding="utf-8")
        manifest = manifest.replace('requested = []',
                                    'requested = ' + _toml_array(request["security"]["requested_permissions"]))
        manifest = manifest.replace('declared = ["read"]',
                                    'declared = ' + _toml_array(request["security"]["declared_effects"] or ["read"]))
        manifest_path.write_text(manifest, encoding="utf-8")

        dependencies = request["dependencies"]
        if dependencies:
            lines = ["schema_version = 1", ""]
            for dep in dependencies:
                lines.extend([
                    "[[dependency]]",
                    "id = " + json.dumps(dep["component_id"]),
                    "version = " + json.dumps(dep["version"]),
                    "api_version = " + json.dumps(dep["api_version"]),
                    "",
                ])
            (project / "component-dependencies.toml").write_text(
                "\n".join(lines), encoding="utf-8"
            )

        # Keep the original, normalized requirements as a reviewable provenance
        # artifact. It is JSON and is not treated as executable source.
        (project / "component-request.json").write_text(
            json.dumps(request, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        # Render only the typed interface explicitly requested by the user.
        # Business logic remains a separate, unimplemented generation stage.
        interface_spec = request["interface"]
        toml_lines = [
            "schema_version = 1",
            "",
            "[interface]",
            "name = " + json.dumps(interface_spec["name"]),
            'version = "1"',
            "",
        ]
        for function in interface_spec["functions"]:
            toml_lines.extend([
                "[[interface.functions]]",
                "name = " + json.dumps(function["name"]),
                "params = [" + ", ".join(
                    "{ name = " + json.dumps(param["name"]) +
                    ", type = " + json.dumps(param["type"]) + " }"
                    for param in function["params"]
                ) + "]",
                "result = " + json.dumps(function["result"]),
                "",
            ])
        interface_contract = project / "component-interface.toml"
        if interface_contract.is_symlink() or not interface_contract.is_file():
            raise DevelopmentError("Trusted interface contract template is missing or unsafe.")
        interface_contract.write_text("\n".join(toml_lines), encoding="utf-8")

        interface = generate_interface(project)
        operation_interface = {"name": interface_spec["name"], "functions": interface_spec["functions"]}
        operations_result = generate_implementation(project, operation_interface, request["operations"]) if request["operations"] else None
        types_result = generate_types(project, request["types"]) if request["types"] else None
        specification = create_development_specification(request)
        test_plan_result = generate_acceptance_test_plan(
            component_dir=project,
            request=request,
            specification=specification,
        )
        generation_manifest = create_generation_manifest(
            component_dir=project,
            request=request,
            specification=specification,
            interface_result=interface,
            types_result=types_result,
            operations_result=operations_result,
            test_plan_result=test_plan_result,
        )
        validation = validate_component(project)
        record = register_component(project, root, registry_path)
        registered = True
        dossier = plan_component(
            component_dir=project,
            components_root=root,
            registry_path=registry_path,
        )
        return {
            "status": "COMPONENT_CREATED_STATIC_PLAN_READY",
            "request_sha256": request["request_sha256"],
            "component": {
                "component_id": record["component_id"],
                "name": record["name"],
                "version": record["version"],
                "directory": str(project),
                "source_sha256": record["source_sha256"],
                "source_files": validation.source_files,
                "generated_interface": interface["generated_file"],
                "interface_functions": interface["function_count"],
                "generated_types": types_result["type_count"] if types_result else 0,
                "generated_types_file": types_result["generated_file"] if types_result else None,
                "generated_operations": operations_result["operation_count"] if operations_result else 0,
                "generated_implementation_file": operations_result["generated_file"] if operations_result else None,
                "generation_manifest": str(project / "alpha-generation-manifest.json"),
                "generation_manifest_sha256": generation_manifest["manifest_sha256"],
                "generated_artifact_count": len(generation_manifest["artifacts"]),
                "acceptance_test_plan": test_plan_result["generated_file"],
                "acceptance_test_case_count": test_plan_result["case_count"],
            },
            "dossier": dossier,
            "actions_performed": [
                "REQUEST_VALIDATED",
                "TRUSTED_TEMPLATE_COPIED",
                "REQUEST_METADATA_RECORDED",
                "INTERFACE_DECLARATIONS_GENERATED",
                *(["TYPE_DECLARATIONS_GENERATED"] if types_result else []),
                *(["PURE_OPERATIONS_GENERATED"] if operations_result else []),
                "ACCEPTANCE_TEST_DESIGN_PLAN_CREATED",
                "GENERATION_PROVENANCE_MANIFEST_CREATED",
                "STATIC_VALIDATION_PASSED",
                "SOURCE_SNAPSHOT_REGISTERED",
                "STATIC_DEPENDENCY_AND_IMPACT_ANALYSIS",
            ],
            "actions_not_performed": [
                "SOURCE_BUSINESS_LOGIC_GENERATION",
                "COMPILATION",
                "TEST_EXECUTION",
                "INSTALLATION",
                "ACTIVATION",
                "CODE_EXECUTION",
                "PERMISSION_GRANTS",
            ],
        }
    except (ComponentRequestError, ComponentCreationError,
            InterfaceGenerationError, TypeGenerationError, OperationGenerationError, GenerationManifestError,
            AcceptanceTestPlanError, ComponentValidationError,
            RegistryError, OrchestrationError, OSError, ValueError) as exc:
        if created and not registered and destination.exists() and not destination.is_symlink():
            shutil.rmtree(destination)
        if registered:
            raise DevelopmentError(
                "Component was registered, but a later planning stage failed. "
                "The registered source was preserved for inspection; no build or execution occurred."
            ) from exc
        raise DevelopmentError(str(exc)) from exc


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create and statically analyze a native ALPHA component from a JSON request."
    )
    parser.add_argument("request_json")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    args = parser.parse_args()
    try:
        result = develop_from_request(
            request_path=args.request_json,
            components_root=args.components_root,
            registry_path=args.registry,
        )
    except (DevelopmentError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Static component creation only: no compiler, test execution, install, activation, code execution, or permission grants.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
