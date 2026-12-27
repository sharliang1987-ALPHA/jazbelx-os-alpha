"""Fail-closed adapter from the component SDK to ALPHA BUILD ENGINE.

This module can prepare a deterministic build request. It cannot execute a build
until BUILD ENGINE has a verified native isolation backend and pinned toolchain.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD_ENGINE = ROOT / "build-engine"
if str(BUILD_ENGINE) not in sys.path:
    sys.path.insert(0, str(BUILD_ENGINE))

from alpha_component_validate import validate_component, ComponentValidationError
from alpha_build_engine.core import (
    EngineError,
    IsolationUnavailable,
    RegistryError as BuildRegistryError,
    NativeBuildRunner,
    create_plan,
    load_registry,
    verify_toolchain,
)

ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$")


class ComponentBuildError(RuntimeError):
    pass


def _source_digest(project: Path) -> str:
    digest = hashlib.sha256()
    files = []
    for item in project.rglob("*"):
        if item.is_symlink():
            raise ComponentBuildError("Component source tree contains a symbolic link.")
        if item.is_file() and (item.suffix in {".rs", ".toml"} or item.name == "Cargo.lock"):
            files.append(item)
    for item in sorted(files, key=lambda p: p.relative_to(project).as_posix()):
        relative = item.relative_to(project).as_posix()
        raw = item.read_bytes()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(raw)).encode("ascii"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(raw).digest())
    return digest.hexdigest()


def prepare_build(
    component_dir: str | Path,
    *,
    components_root: str | Path,
    registry_path: str | Path,
    workspace_root: str | Path,
    toolchain_registry: str | Path,
) -> dict:
    supplied = Path(component_dir).expanduser()
    if supplied.is_symlink():
        raise ComponentBuildError("Component root must not be a symbolic link.")
    project = supplied.resolve(strict=True)
    components = Path(components_root).expanduser()
    if components.is_symlink():
        raise ComponentBuildError("Components root must not be a symbolic link.")
    components = components.resolve(strict=True)
    try:
        relative = project.relative_to(components).as_posix()
    except ValueError as exc:
        raise ComponentBuildError("Component must be inside the approved components root.") from exc
    if relative in {"", "."} or relative.startswith("../"):
        raise ComponentBuildError("Invalid component path.")

    report = validate_component(project)
    digest = _source_digest(project)

    # Require an exact prior metadata record. Registration is not a build approval.
    from alpha_component_registry import list_components
    records = list_components(registry_path)
    matching = [
        record for record in records
        if record["component_id"] == report.component_id
        and record["version"] == report.version
        and record["relative_path"] == relative
    ]
    if len(matching) != 1 or matching[0]["source_sha256"] != digest:
        raise ComponentBuildError("Component is not registered at this exact source digest.")

    workspace = Path(workspace_root).expanduser()
    if not workspace.is_absolute():
        raise ComponentBuildError("Build workspace root must be an absolute path.")
    if workspace.is_symlink() or not workspace.exists() or not workspace.is_dir():
        raise ComponentBuildError("Build workspace root must be an existing non-symlink directory.")

    registry_file = Path(toolchain_registry).expanduser()
    toolchains = load_registry(registry_file)
    toolchain_id = "alpha-native"
    if toolchain_id not in toolchains:
        return {
            "status": "BLOCKED",
            "reason_code": "TOOLCHAIN_NOT_REGISTERED",
            "component_id": report.component_id,
            "version": report.version,
            "source_sha256": digest,
            "next_action": "Provision and independently verify an offline alpha-native toolchain.",
            "build_executed": False,
            "host_fallback": False,
        }

    toolchain = toolchains[toolchain_id]
    verify_toolchain(toolchain)
    output = workspace / report.component_id.replace(".", "-") / report.version
    plan = create_plan(
        {
            "target": "host-rust-rlib",
            "toolchain": toolchain_id,
            "source": str(project),
            "output": str(output),
            "network": False,
            "timeout_seconds": 1800,
        },
        toolchains,
    )
    try:
        NativeBuildRunner().run(plan)
    except IsolationUnavailable as exc:
        return {
            "status": "BLOCKED",
            "reason_code": "ISOLATION_UNAVAILABLE",
            "component_id": report.component_id,
            "version": report.version,
            "source_sha256": digest,
            "detail": str(exc),
            "build_executed": False,
            "host_fallback": False,
        }
    except EngineError as exc:
        raise ComponentBuildError(str(exc)) from exc

    # NativeBuildRunner is deliberately non-executable in the current foundation.
    raise ComponentBuildError("Unexpected runner return: BUILD ENGINE must not report success without an artifact.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare a native component build request; fail closed until isolation is verified.")
    parser.add_argument("component_dir")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--workspace-root", required=True)
    parser.add_argument("--toolchain-registry", default=str(BUILD_ENGINE / "toolchains.toml"))
    args = parser.parse_args()
    try:
        result = prepare_build(
            args.component_dir,
            components_root=args.components_root,
            registry_path=args.registry,
            workspace_root=args.workspace_root,
            toolchain_registry=args.toolchain_registry,
        )
    except (ComponentBuildError, ComponentValidationError, BuildRegistryError, EngineError, OSError) as exc:
        result = {"status": "BLOCKED", "reason_code": "VALIDATION_OR_ENGINE_ERROR", "detail": str(exc), "build_executed": False}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
