"""Orchestrate scaffold -> static validation -> metadata registration.

This factory does not compile, install, activate, grant permissions, or execute code.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from alpha_component_new import create_component, ComponentCreationError
from alpha_component_validate import validate_component, ComponentValidationError
from alpha_component_registry import register_component, RegistryError
from alpha_component_interface_generator import generate_interface, InterfaceGenerationError

FOLDER_RE = re.compile(r"[^a-z0-9]+")
MAX_COMPONENTS_ROOT_DEPTH = 1


class FactoryError(ValueError):
    pass


def _safe_components_root(value: str | Path) -> Path:
    supplied = Path(value).expanduser()
    if supplied.is_symlink():
        raise FactoryError("Components root must not be a symbolic link.")
    root = supplied.resolve(strict=True)
    if not root.is_dir():
        raise FactoryError("Components root must be an existing directory.")
    return root


def _folder_name(component_id: str) -> str:
    if not isinstance(component_id, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", component_id):
        raise FactoryError("Invalid component ID.")
    name = FOLDER_RE.sub("-", component_id).strip("-")
    if not name:
        raise FactoryError("Cannot derive a safe component directory name.")
    return name


def prepare_component(
    *,
    components_root: str | Path,
    component_id: str,
    name: str,
    registry_path: str | Path,
) -> dict:
    root = _safe_components_root(components_root)
    destination = root / _folder_name(component_id)
    if destination.exists() or destination.is_symlink():
        raise FactoryError("Component destination already exists; refusing to overwrite.")
    try:
        created = create_component(destination, component_id=component_id, name=name)
        interface = generate_interface(created)
        validation = validate_component(created)
        record = register_component(created, root, registry_path)
    except (ComponentCreationError, ComponentValidationError, RegistryError, InterfaceGenerationError, OSError) as exc:
        raise FactoryError(str(exc)) from exc

    return {
        "component_id": record["component_id"],
        "name": record["name"],
        "version": record["version"],
        "kind": record["kind"],
        "api_version": record["api_version"],
        "directory": str(created),
        "source_sha256": record["source_sha256"],
        "source_files": validation.source_files,
        "source_bytes": validation.source_bytes,
        "generated_interface": interface["generated_file"],
        "interface_name": interface["interface_name"],
        "interface_functions": interface["function_count"],
        "registry_state": record["state"],
        "next_state": "BUILD_PENDING",
        "actions_performed": ["SCAFFOLD_CREATED", "INTERFACE_GENERATED", "STATIC_VALIDATION_PASSED", "METADATA_REGISTERED"],
        "actions_not_performed": ["COMPILE", "TEST", "INSTALL", "ACTIVATE", "EXECUTE", "GRANT_PERMISSIONS"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare an ALPHA native component through scaffold, static validation and metadata registration."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="Create, validate and register a component scaffold.")
    create.add_argument("--components-root", required=True)
    create.add_argument("--id", required=True, dest="component_id")
    create.add_argument("--name", required=True)
    create.add_argument("--registry", required=True)
    args = parser.parse_args()
    try:
        result = prepare_component(
            components_root=args.components_root,
            component_id=args.component_id,
            name=args.name,
            registry_path=args.registry,
        )
    except (FactoryError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Metadata only: no build, tests, installation, activation, execution, or permissions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
