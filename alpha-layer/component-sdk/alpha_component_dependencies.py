"""Deterministic, fail-closed resolver for ALPHA native component dependencies.

Dependency declarations live in component-dependencies.toml so the v1 component
manifest and registry schema remain unchanged. Only exact versions are accepted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import tomllib
from pathlib import Path

from alpha_component_registry import list_components
from alpha_component_validate import validate_component

ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_DECLARATION_BYTES = 64 * 1024
MAX_COMPONENTS = 256
MAX_DEPENDENCIES = 1024


class DependencyResolutionError(ValueError):
    pass


def _read_declarations(project: Path) -> list[dict]:
    path = project / "component-dependencies.toml"
    if path.is_symlink():
        raise DependencyResolutionError("Dependency declaration must not be a symbolic link.")
    if not path.exists():
        return []
    if not path.is_file() or path.stat().st_size > MAX_DECLARATION_BYTES:
        raise DependencyResolutionError("Dependency declaration is not a regular file or exceeds 64 KiB.")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise DependencyResolutionError("Dependency declaration is invalid UTF-8 TOML.") from exc
    if set(data) != {"schema_version", "dependency"}:
        raise DependencyResolutionError("Dependency declaration has missing or unsupported top-level keys.")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise DependencyResolutionError("Unsupported dependency declaration schema.")
    deps = data["dependency"]
    if not isinstance(deps, list) or len(deps) > MAX_DEPENDENCIES:
        raise DependencyResolutionError("Dependency list is invalid or too large.")
    seen = set()
    for dep in deps:
        if not isinstance(dep, dict) or set(dep) != {"id", "version", "api_version"}:
            raise DependencyResolutionError("Each dependency must declare exactly id, version and api_version.")
        if not isinstance(dep["id"], str) or not ID_RE.fullmatch(dep["id"]):
            raise DependencyResolutionError("Invalid dependency component ID.")
        if not isinstance(dep["version"], str) or not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", dep["version"]):
            raise DependencyResolutionError("Dependency version must be exact semantic version syntax.")
        if dep["api_version"] != "1":
            raise DependencyResolutionError("Unsupported dependency API version.")
        if dep["id"] in seen:
            raise DependencyResolutionError("Duplicate dependency identity.")
        seen.add(dep["id"])
    return deps



def _verified_record_path(record: dict, components_root: Path) -> Path:
    relative = Path(record["relative_path"])
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise DependencyResolutionError("Registry contains an unsafe relative component path.")
    candidate = components_root
    for part in relative.parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise DependencyResolutionError("Component path contains a symbolic link.")
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(components_root)
    except ValueError as exc:
        raise DependencyResolutionError("Component path escapes approved components root.") from exc
    if not resolved.is_dir():
        raise DependencyResolutionError("Registered component path is not a directory.")
    report = validate_component(resolved)
    if report.component_id != record["component_id"] or report.version != record["version"] or report.api_version != record["api_version"]:
        raise DependencyResolutionError("Registered component manifest identity no longer matches.")
    digest = hashlib.sha256()
    files = []
    for item in resolved.rglob("*"):
        if item.is_symlink():
            raise DependencyResolutionError("Component source tree contains a symbolic link.")
        if item.is_file() and (item.suffix in {".rs", ".toml"} or item.name in {"Cargo.lock", "component-request.json"}):
            files.append(item)
    for item in sorted(files, key=lambda p: p.relative_to(resolved).as_posix()):
        raw = item.read_bytes()
        digest.update(item.relative_to(resolved).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(raw)).encode("ascii"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(raw).digest())
    if digest.hexdigest() != record["source_sha256"]:
        raise DependencyResolutionError("Registered source digest does not match current component files.")
    return resolved

def resolve_dependencies(component_dir: str | Path, *, components_root: str | Path, registry_path: str | Path) -> dict:
    supplied = Path(component_dir).expanduser()
    if supplied.is_symlink():
        raise DependencyResolutionError("Root component directory must not be a symbolic link.")
    root = supplied.resolve(strict=True)
    if not root.is_dir():
        raise DependencyResolutionError("Root component must be a directory.")
    supplied_components = Path(components_root).expanduser()
    if supplied_components.is_symlink():
        raise DependencyResolutionError("Components root must not be a symbolic link.")
    components = supplied_components.resolve(strict=True)
    if not components.is_dir():
        raise DependencyResolutionError("Components root must be a directory.")
    try:
        relative_root = root.relative_to(components).as_posix()
    except ValueError as exc:
        raise DependencyResolutionError("Root component is outside the approved components root.") from exc
    records = list_components(registry_path)
    by_key = {(r["component_id"], r["version"]): r for r in records}
    root_records = [r for r in records if r["relative_path"] == relative_root]
    if len(root_records) != 1:
        raise DependencyResolutionError("Root component must have one exact registered path.")
    root_record = root_records[0]
    verified_root = _verified_record_path(root_record, components)
    if verified_root != root:
        raise DependencyResolutionError("Root path does not match its registered directory.")
    if root_record["state"] != "STATICALLY_VALIDATED" or not SHA_RE.fullmatch(root_record["source_sha256"]):
        raise DependencyResolutionError("Root component registry state or source digest is invalid.")

    selected: dict[tuple[str, str], dict] = {}
    graph: dict[tuple[str, str], list[tuple[str, str]]] = {}
    visiting: list[tuple[str, str]] = []
    visited: set[tuple[str, str]] = set()

    def visit(record: dict, project_path: Path) -> None:
        key = (record["component_id"], record["version"])
        if key in visiting:
            cycle = visiting[visiting.index(key):] + [key]
            raise DependencyResolutionError("Dependency cycle: " + " -> ".join(f"{i}@{v}" for i, v in cycle))
        if key in visited:
            return
        if len(selected) >= MAX_COMPONENTS:
            raise DependencyResolutionError("Resolved component graph exceeds 256 components.")
        visiting.append(key)
        selected[key] = record
        deps = _read_declarations(project_path)
        edges = []
        for dep in sorted(deps, key=lambda x: x["id"]):
            dep_key = (dep["id"], dep["version"])
            target = by_key.get(dep_key)
            if target is None:
                raise DependencyResolutionError(f"Missing exact dependency: {dep['id']}@{dep['version']}")
            if target["api_version"] != dep["api_version"]:
                raise DependencyResolutionError(f"API mismatch for dependency: {dep['id']}")
            if target["state"] != "STATICALLY_VALIDATED":
                raise DependencyResolutionError(f"Dependency is not statically validated: {dep['id']}")
            target_path = _verified_record_path(target, components)
            edges.append(dep_key)
            visit(target, target_path)
        graph[key] = edges
        visiting.pop()
        visited.add(key)

    visit(root_record, root)
    order: list[tuple[str, str]] = []
    emitted: set[tuple[str, str]] = set()

    def emit(key: tuple[str, str]) -> None:
        if key in emitted:
            return
        for dep_key in graph.get(key, []):
            emit(dep_key)
        emitted.add(key)
        order.append(key)

    emit((root_record["component_id"], root_record["version"]))
    plan = [
        {
            "component_id": key[0],
            "version": key[1],
            "api_version": selected[key]["api_version"],
            "relative_path": selected[key]["relative_path"],
            "source_sha256": selected[key]["source_sha256"],
        }
        for key in order
    ]
    lock_payload = {"schema_version": 1, "root": plan[-1], "build_order": plan}
    canonical = json.dumps(lock_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "status": "RESOLVED",
        "root_component": root_record["component_id"],
        "component_count": len(plan),
        "build_order": plan,
        "lock_sha256": hashlib.sha256(canonical).hexdigest(),
        "lock": lock_payload,
        "build_executed": False,
        "permissions_granted": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Resolve exact-version ALPHA component dependencies without building.")
    parser.add_argument("component_dir")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        root = Path(args.component_dir).expanduser().resolve(strict=True)
        result = resolve_dependencies(root, components_root=args.components_root, registry_path=args.registry)
    except (DependencyResolutionError, OSError, ValueError) as exc:
        parser.error(str(exc))
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output + "\n", encoding="utf-8")
    print(output)
    print("Resolution only: no build, install, activation, execution or permission grant.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
