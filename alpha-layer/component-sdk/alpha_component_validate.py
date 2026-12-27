"""Static, fail-closed validation for ALPHA native component projects."""
from __future__ import annotations
import argparse
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$")
VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{0,212}$")
ALLOWED_KINDS = {"rust-library"}
ALLOWED_EFFECTS = {"read", "write", "network", "process", "system"}
PERMISSION_RE = re.compile(r"^(filesystem\.(read|write)|network\.(connect|listen)|process\.(spawn)|system\.(service))$")
MAX_MANIFEST_BYTES = 64 * 1024
MAX_CARGO_BYTES = 256 * 1024
MAX_SOURCE_FILES = 10_000
MAX_SOURCE_FILE_BYTES = 4 * 1024 * 1024

class ComponentValidationError(ValueError):
    pass

@dataclass(frozen=True)
class ValidationReport:
    component_id: str
    name: str
    version: str
    kind: str
    api_version: str
    requested_permissions: tuple[str, ...]
    declared_effects: tuple[str, ...]
    source_files: int
    source_bytes: int
    lockfile_present: bool

def _read_toml(path: Path, limit: int) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ComponentValidationError(f"Required regular file is missing or unsafe: {path.name}")
    raw = path.read_bytes()
    if len(raw) > limit:
        raise ComponentValidationError(f"{path.name} exceeds its size limit.")
    try:
        value = tomllib.loads(raw.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ComponentValidationError(f"{path.name} is not valid UTF-8 TOML.") from exc
    if not isinstance(value, dict):
        raise ComponentValidationError(f"{path.name} must contain a TOML table.")
    return value

def _exact_keys(table: dict, expected: set[str], label: str) -> None:
    if set(table) != expected:
        missing = sorted(expected - set(table))
        extra = sorted(set(table) - expected)
        raise ComponentValidationError(f"{label} keys mismatch; missing={missing}, unsupported={extra}")

def validate_component(root: str | Path) -> ValidationReport:
    supplied_root = Path(root).expanduser()
    if supplied_root.is_symlink():
        raise ComponentValidationError("Component root must not be a symbolic link.")
    project = supplied_root.resolve(strict=True)
    if not project.is_dir():
        raise ComponentValidationError("Component root must be a directory.")
    manifest = _read_toml(project / "component.toml", MAX_MANIFEST_BYTES)
    _exact_keys(manifest, {"schema_version", "component", "build", "permissions", "effects", "dependencies"}, "manifest")
    if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
        raise ComponentValidationError("Unsupported component manifest schema_version.")
    component, build, permissions, effects, dependencies = (manifest[k] for k in ("component", "build", "permissions", "effects", "dependencies"))
    for table, label in ((component, "component"), (build, "build"), (permissions, "permissions"), (effects, "effects"), (dependencies, "dependencies")):
        if not isinstance(table, dict):
            raise ComponentValidationError(f"{label} must be a TOML table.")
    _exact_keys(component, {"id", "name", "version", "kind", "api_version"}, "component")
    _exact_keys(build, {"language", "edition", "target", "network"}, "build")
    _exact_keys(permissions, {"requested"}, "permissions")
    _exact_keys(effects, {"declared"}, "effects")
    _exact_keys(dependencies, {"policy", "lockfile"}, "dependencies")
    cid, name, version, kind, api = (component[k] for k in ("id", "name", "version", "kind", "api_version"))
    if not isinstance(cid, str) or not ID_RE.fullmatch(cid):
        raise ComponentValidationError("Invalid component ID.")
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ComponentValidationError("Invalid component name.")
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise ComponentValidationError("Version must use semantic version syntax.")
    if kind not in ALLOWED_KINDS:
        raise ComponentValidationError("Component kind is not supported by this SDK version.")
    if api != "1":
        raise ComponentValidationError("Unsupported ALPHA component API version.")
    if build != {"language": "rust", "edition": "2021", "target": "host", "network": False}:
        raise ComponentValidationError("Rust library build settings must match the approved offline profile.")
    requested, declared = permissions["requested"], effects["declared"]
    if not isinstance(requested, list) or any(not isinstance(x, str) or not PERMISSION_RE.fullmatch(x) for x in requested):
        raise ComponentValidationError("Requested permissions contain an invalid capability identifier.")
    if len(requested) != len(set(requested)):
        raise ComponentValidationError("Requested permissions must be unique.")
    if not isinstance(declared, list) or any(not isinstance(x, str) or x not in ALLOWED_EFFECTS for x in declared):
        raise ComponentValidationError("Declared effects contain an unsupported value.")
    if len(declared) != len(set(declared)):
        raise ComponentValidationError("Declared effects must be unique.")
    if dependencies != {"policy": "locked-offline", "lockfile": "Cargo.lock"}:
        raise ComponentValidationError("Dependencies must use the pinned offline Cargo.lock policy.")
    cargo = _read_toml(project / "Cargo.toml", MAX_CARGO_BYTES)
    package, lib = cargo.get("package"), cargo.get("lib", {})
    if not isinstance(lib, dict):
        raise ComponentValidationError("Cargo lib configuration must be a table.")
    if set(cargo) - {"package", "lib", "dependencies"}:
        raise ComponentValidationError("Unsupported Cargo top-level configuration.")
    if cargo.get("dependencies", {}) != {}:
        raise ComponentValidationError("External Cargo dependencies are disabled until lockfile and provenance verification is implemented.")
    if not isinstance(package, dict) or set(package) != {"name", "version", "edition", "license"}:
        raise ComponentValidationError("Cargo package keys must match the minimal approved template; build scripts and extra settings are not accepted.")
    if package.get("version") != version or package.get("edition") != "2021" or package.get("license") != "UNLICENSED":
        raise ComponentValidationError("Cargo package version/edition/license must match the approved component profile.")
    crate_name = package.get("name")
    if not isinstance(crate_name, str) or not NAME_RE.fullmatch(crate_name):
        raise ComponentValidationError("Cargo package name is invalid.")
    if set(lib) != {"crate-type"} or lib.get("crate-type") != ["rlib"]:
        raise ComponentValidationError("Initial SDK only accepts an rlib with no extra Cargo lib settings.")
    source_root = project / "src"
    if source_root.is_symlink() or not source_root.is_dir():
        raise ComponentValidationError("Component src/ directory is required and must not be a symlink.")
    count = total = 0
    for item in project.rglob("*"):
        if item.is_symlink():
            raise ComponentValidationError("Component source tree must not contain symbolic links.")
        if item.is_file() and item.suffix in {".rs", ".toml"}:
            count += 1
            size = item.stat().st_size
            if size > MAX_SOURCE_FILE_BYTES:
                raise ComponentValidationError("A source or manifest file exceeds 4 MiB.")
            total += size
    if count == 0 or count > MAX_SOURCE_FILES:
        raise ComponentValidationError("Source file count is invalid or exceeds the limit.")
    if not (source_root / "lib.rs").is_file() or (source_root / "lib.rs").is_symlink():
        raise ComponentValidationError("Rust library src/lib.rs is required.")
    lockfile = project / "Cargo.lock"
    if lockfile.is_symlink() or not lockfile.is_file():
        raise ComponentValidationError("Cargo.lock is required and must be a regular file.")
    if lockfile.stat().st_size > MAX_CARGO_BYTES:
        raise ComponentValidationError("Cargo.lock exceeds its size limit.")
    lock_data = _read_toml(lockfile, MAX_CARGO_BYTES)
    if lock_data.get("version") != 4 or lock_data.get("package", []) != []:
        raise ComponentValidationError("Initial SDK accepts only dependency-free Cargo.lock version 4.")
    return ValidationReport(cid, name, version, kind, api, tuple(requested), tuple(declared), count, total, True)

def main() -> int:
    parser = argparse.ArgumentParser(description="Validate an ALPHA native component manifest and source tree.")
    parser.add_argument("component_dir")
    args = parser.parse_args()
    try:
        report = validate_component(args.component_dir)
    except (ComponentValidationError, OSError) as exc:
        parser.error(str(exc))
    print(f"VALIDATED_STATICALLY: {report.component_id} {report.version} ({report.kind})")
    print(f"API={report.api_version}; source_files={report.source_files}; source_bytes={report.source_bytes}; lockfile_present={report.lockfile_present}")
    print("No permissions granted. No compilation, installation, activation, or execution performed.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
