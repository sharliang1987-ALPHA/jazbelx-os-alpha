"""Local, fail-closed catalog for statically validated ALPHA components.

The registry is metadata only. It never loads, executes, installs, or authorizes code.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from alpha_component_validate import validate_component

REGISTRY_SCHEMA = 1
MAX_REGISTRY_BYTES = 8 * 1024 * 1024
MAX_COMPONENTS = 10_000
COMPONENT_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$")


class RegistryError(ValueError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tree_digest(project: Path) -> tuple[str, int, int]:
    digest = hashlib.sha256()
    file_count = 0
    total_bytes = 0
    for item in sorted(project.rglob("*"), key=lambda p: p.relative_to(project).as_posix()):
        if item.is_symlink():
            raise RegistryError("Component source tree contains a symbolic link.")
        if not item.is_file():
            continue
        relative = item.relative_to(project).as_posix()
        if relative.startswith("../") or relative.startswith("/"):
            raise RegistryError("Component path escapes its project root.")
        if item.suffix not in {".rs", ".toml"} and item.name not in {"Cargo.lock", "component-request.json", "alpha-generation-manifest.json", "alpha_acceptance_test_plan.json"}:
            continue
        size = item.stat().st_size
        if size > 4 * 1024 * 1024:
            raise RegistryError("Component source file exceeds 4 MiB.")
        file_hash = _sha256(item)
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(size).encode("ascii"))
        digest.update(b"\0")
        digest.update(bytes.fromhex(file_hash))
        file_count += 1
        total_bytes += size
    return digest.hexdigest(), file_count, total_bytes


def _load_registry(path: Path) -> dict:
    if path.is_symlink():
        raise RegistryError("Registry file must not be a symbolic link.")
    if not path.exists():
        return {"schema_version": REGISTRY_SCHEMA, "components": []}
    if not path.is_file():
        raise RegistryError("Registry path must be a regular file.")
    if path.stat().st_size > MAX_REGISTRY_BYTES:
        raise RegistryError("Registry file exceeds 8 MiB.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryError("Registry is not valid UTF-8 JSON.") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "components"}:
        raise RegistryError("Registry structure is invalid.")
    if type(data["schema_version"]) is not int or data["schema_version"] != REGISTRY_SCHEMA:
        raise RegistryError("Unsupported registry schema version.")
    if not isinstance(data["components"], list) or len(data["components"]) > MAX_COMPONENTS:
        raise RegistryError("Registry component list is invalid or too large.")
    seen = set()
    for record in data["components"]:
        expected = {
            "component_id", "name", "version", "kind", "api_version",
            "relative_path", "source_sha256", "source_files", "source_bytes",
            "state", "registered_at",
        }
        if not isinstance(record, dict) or set(record) != expected:
            raise RegistryError("Registry contains an invalid component record.")
        key = (record["component_id"], record["version"])
        if key in seen:
            raise RegistryError("Registry contains duplicate component identity/version.")
        seen.add(key)
        if record["state"] != "STATICALLY_VALIDATED":
            raise RegistryError("Registry contains an unsupported lifecycle state.")
        if not isinstance(record["source_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", record["source_sha256"]):
            raise RegistryError("Registry contains an invalid source digest.")
    return data


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise RegistryError("Registry parent directory must not be a symbolic link.")
    fd, temporary = tempfile.mkstemp(prefix=".alpha-registry-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(data, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def register_component(project_root: str | Path, components_root: str | Path, registry_path: str | Path) -> dict:
    supplied = Path(project_root).expanduser()
    if supplied.is_symlink():
        raise RegistryError("Component root must not be a symbolic link.")
    project = supplied.resolve(strict=True)
    supplied_root = Path(components_root).expanduser()
    if supplied_root.is_symlink():
        raise RegistryError("Components root must not be a symbolic link.")
    root = supplied_root.resolve(strict=True)
    if not root.is_dir():
        raise RegistryError("Components root must be an existing directory.")
    try:
        relative = project.relative_to(root).as_posix()
    except ValueError as exc:
        raise RegistryError("Component must be located inside the approved components root.") from exc
    if relative in {"", "."} or relative.startswith("../"):
        raise RegistryError("Invalid component relative path.")

    report = validate_component(project)
    source_digest, source_files, source_bytes = _tree_digest(project)
    registry = Path(registry_path).expanduser()
    if registry.is_symlink():
        raise RegistryError("Registry file must not be a symbolic link.")
    registry.parent.mkdir(parents=True, exist_ok=True)
    if registry.parent.is_symlink():
        raise RegistryError("Registry parent directory must not be a symbolic link.")
    lock_path = registry.with_name(registry.name + ".lock")
    if lock_path.is_symlink():
        raise RegistryError("Registry lock must not be a symbolic link.")

    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        data = _load_registry(registry)
        key = (report.component_id, report.version)
        for existing in data["components"]:
            if (existing["component_id"], existing["version"]) == key:
                if existing["source_sha256"] == source_digest and existing["relative_path"] == relative:
                    return existing
                raise RegistryError("This component ID/version is already registered with different content.")
        if len(data["components"]) >= MAX_COMPONENTS:
            raise RegistryError("Registry component limit reached.")
        record = {
            "component_id": report.component_id,
            "name": report.name,
            "version": report.version,
            "kind": report.kind,
            "api_version": report.api_version,
            "relative_path": relative,
            "source_sha256": source_digest,
            "source_files": source_files,
            "source_bytes": source_bytes,
            "state": "STATICALLY_VALIDATED",
            "registered_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        data["components"].append(record)
        data["components"].sort(key=lambda item: (item["component_id"], item["version"]))
        _atomic_write(registry, data)
        return record
    finally:
        os.close(lock_fd)


def list_components(registry_path: str | Path) -> list[dict]:
    data = _load_registry(Path(registry_path).expanduser())
    return list(data["components"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage the local ALPHA component metadata registry.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="Register a statically validated component.")
    add.add_argument("component_dir")
    add.add_argument("--components-root", required=True)
    add.add_argument("--registry", required=True)
    show = sub.add_parser("list", help="List registered component metadata.")
    show.add_argument("--registry", required=True)
    args = parser.parse_args()
    try:
        if args.command == "add":
            result = register_component(args.component_dir, args.components_root, args.registry)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(list_components(args.registry), ensure_ascii=False, indent=2))
    except (RegistryError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print("Metadata only: no permissions granted; no build, install, activation, or execution performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
