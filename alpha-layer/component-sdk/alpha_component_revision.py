"""Create immutable, versioned source revisions of an ALPHA component.

A revision copies a validated source tree into a new destination, changes only
the component/package version fields, validates and registers the new snapshot.
It never overwrites the source revision or builds/executes component code.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import tempfile
import tomllib
from pathlib import Path

from alpha_component_validate import validate_component, ComponentValidationError
from alpha_component_registry import register_component, list_components, _tree_digest, RegistryError

VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
MAX_FILES = 10_000
MAX_BYTES = 256 * 1024 * 1024


class RevisionError(ValueError):
    pass


def _next_patch(version: str) -> str:
    match = re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version)
    if not match:
        raise RevisionError("Automatic patch increment requires a stable major.minor.patch version.")
    major, minor, patch = map(int, match.groups())
    return f"{major}.{minor}.{patch + 1}"


def _rewrite_version(path: Path, table: str, version: str) -> None:
    raw = path.read_text(encoding="utf-8")
    lines = raw.splitlines(keepends=True)
    in_table = False
    changed = 0
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_table = stripped == f"[{table}]"
            continue
        if in_table and re.match(r"^\s*version\s*=", line):
            newline = "\n" if line.endswith("\n") else ""
            lines[index] = f'version = "{version}"{newline}'
            changed += 1
    if changed != 1:
        raise RevisionError(f"Expected exactly one version field in [{table}] of {path.name}.")
    path.write_text("".join(lines), encoding="utf-8")


def _copy_tree(source: Path, destination: Path) -> tuple[int, int]:
    count = total = 0
    destination.mkdir(mode=0o700, parents=False, exist_ok=False)
    for item in sorted(source.rglob("*"), key=lambda p: p.relative_to(source).as_posix()):
        relative = item.relative_to(source)
        target = destination / relative
        if item.is_symlink():
            raise RevisionError("Source revision contains a symbolic link.")
        if item.is_dir():
            target.mkdir(mode=0o700, exist_ok=True)
            continue
        if not item.is_file():
            raise RevisionError("Source revision contains a special filesystem entry.")
        info = item.stat()
        if info.st_size > 16 * 1024 * 1024:
            raise RevisionError("A source file exceeds 16 MiB.")
        count += 1
        total += info.st_size
        if count > MAX_FILES or total > MAX_BYTES:
            raise RevisionError("Source revision exceeds configured inventory limits.")
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with item.open("rb") as reader, target.open("xb") as writer:
            shutil.copyfileobj(reader, writer, length=1024 * 1024)
            writer.flush()
            os.fsync(writer.fileno())
        os.chmod(target, stat.S_IMODE(info.st_mode) & 0o644)
    return count, total


def create_revision(*, source_dir: str | Path, components_root: str | Path,
                    registry_path: str | Path, new_version: str | None = None) -> dict:
    source_arg = Path(source_dir).expanduser()
    root_arg = Path(components_root).expanduser()
    if not source_arg.is_absolute() or source_arg.is_symlink() or not source_arg.is_dir():
        raise RevisionError("Source component must be an absolute non-symlink directory.")
    if not root_arg.is_absolute() or root_arg.is_symlink() or not root_arg.is_dir():
        raise RevisionError("Components root must be an absolute non-symlink directory.")
    source = source_arg.resolve(strict=True)
    root = root_arg.resolve(strict=True)
    try:
        source.relative_to(root)
    except ValueError as exc:
        raise RevisionError("Source component must be inside the approved components root.") from exc
    report = validate_component(source)
    version = new_version or _next_patch(report.version)
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise RevisionError("New version must use semantic version syntax.")
    if version == report.version:
        raise RevisionError("A revision must use a different component version.")
    if (root / source.name).resolve() == source and source.parent != root:
        pass
    previous_records = [
        r for r in list_components(registry_path)
        if r["component_id"] == report.component_id and r["version"] == report.version
    ]
    if len(previous_records) != 1:
        raise RevisionError("Source revision must have one exact matching registry record.")
    previous_digest, _, _ = _tree_digest(source)\n    if previous_digest != previous_records[0]["source_sha256"]:\n        raise RevisionError("Source content no longer matches its registered digest.")
    destination = root / f"{source.name}--{version}"
    if destination.exists() or destination.is_symlink():
        raise RevisionError("Revision destination already exists; refusing overwrite.")

    temp = Path(tempfile.mkdtemp(prefix=".alpha-revision-", dir=str(root)))
    os.chmod(temp, 0o700)
    staged = temp / "component"
    try:
        count, total = _copy_tree(source, staged)
        _rewrite_version(staged / "component.toml", "component", version)
        _rewrite_version(staged / "Cargo.toml", "package", version)
        new_report = validate_component(staged)
        if new_report.component_id != report.component_id or new_report.version != version:
            raise RevisionError("New revision identity validation failed.")
        # Rename the complete validated snapshot into its immutable destination.
        os.replace(staged, destination)
        root_fd = os.open(root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(root_fd)
        finally:
            os.close(root_fd)
        try:\n            record = register_component(destination, root, registry_path)\n        except (OSError, RegistryError, ValueError):\n            shutil.rmtree(destination, ignore_errors=True)\n            raise
        return {
            "status": "REVISION_CREATED_AND_REGISTERED",
            "component_id": record["component_id"],
            "previous_version": report.version,
            "new_version": record["version"],
            "previous_source_sha256": previous_digest,
            "source_sha256": record["source_sha256"],
            "directory": str(destination),
            "copied_files": count,
            "copied_bytes": total,
            "registry_state": record["state"],
            "previous_revision_preserved": True,
            "build_performed": False,
            "tests_executed": False,
            "permissions_granted": False,
            "component_code_executed": False,
        }
    except (OSError, ComponentValidationError, RegistryError) as exc:
        raise RevisionError("Could not create and register immutable component revision.") from exc
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a new immutable ALPHA component source revision.")
    parser.add_argument("source_dir")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--version")
    args = parser.parse_args()
    try:
        result = create_revision(source_dir=args.source_dir,
                                 components_root=args.components_root,
                                 registry_path=args.registry,
                                 new_version=args.version)
    except (RevisionError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Source revision only: no compilation, tests, installation, activation, or permission grant.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
