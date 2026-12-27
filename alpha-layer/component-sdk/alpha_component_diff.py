"""Static comparison of two registered ALPHA component source revisions.

This analyzer reads source and manifests only. ABI findings are conservative
textual indicators, not a compiler-backed ABI guarantee.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from alpha_component_registry import list_components, _tree_digest, RegistryError
from alpha_component_validate import validate_component, ComponentValidationError

PUBLIC_RE = re.compile(
    r"^\\s*pub(?:\\([^)]*\\))?\\s+(?:(?:async|unsafe|const)\\s+)*"
    r"(fn|struct|enum|trait|type|const|static)\\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.MULTILINE,
)
    re.MULTILINE,
)


class ComponentDiffError(ValueError):
    pass


def _source_files(root: Path) -> dict[str, dict]:
    result = {}
    for item in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        if item.is_symlink():
            raise ComponentDiffError("Revision contains a symbolic link.")
        if not item.is_file() or (item.suffix not in {".rs", ".toml"} and item.name != "Cargo.lock"):
            continue
        relative = item.relative_to(root).as_posix()
        raw = item.read_bytes()
        result[relative] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size": len(raw),
            "public_symbols": sorted({
                f"{kind}:{name}"
                for kind, name in PUBLIC_RE.findall(raw.decode("utf-8", errors="replace"))
            }) if item.suffix == ".rs" else [],
        }
    return result


def _registered_revision(records: list[dict], component_id: str, version: str,
                         root: Path) -> tuple[dict, Path]:
    matches = [r for r in records if r["component_id"] == component_id and r["version"] == version]
    if len(matches) != 1:
        raise ComponentDiffError(f"Expected exactly one registered revision: {component_id} {version}")
    record = matches[0]
    project = root / record["relative_path"]
    if project.is_symlink() or not project.is_dir():
        raise ComponentDiffError("Registered revision path is missing or unsafe.")
    report = validate_component(project)
    if report.component_id != component_id or report.version != version:
        raise ComponentDiffError("Manifest identity differs from registry identity.")
    digest, _, _ = _tree_digest(project)
    if digest != record["source_sha256"]:
        raise ComponentDiffError("Registered source digest no longer matches its content.")
    return record, project


def compare_revisions(*, components_root: str | Path, registry_path: str | Path,
                      component_id: str, from_version: str, to_version: str) -> dict:
    supplied = Path(components_root).expanduser()
    if not supplied.is_absolute() or supplied.is_symlink() or not supplied.is_dir():
        raise ComponentDiffError("Components root must be an absolute non-symlink directory.")
    root = supplied.resolve(strict=True)
    records = list_components(registry_path)
    old_record, old_root = _registered_revision(records, component_id, from_version, root)
    new_record, new_root = _registered_revision(records, component_id, to_version, root)
    old_files = _source_files(old_root)
    new_files = _source_files(new_root)
    old_names, new_names = set(old_files), set(new_files)
    added = sorted(new_names - old_names)
    removed = sorted(old_names - new_names)
    changed = sorted(name for name in old_names & new_names
                     if old_files[name]["sha256"] != new_files[name]["sha256"])

    old_symbols = {symbol for item in old_files.values() for symbol in item["public_symbols"]}
    new_symbols = {symbol for item in new_files.values() for symbol in item["public_symbols"]}
    removed_symbols = sorted(old_symbols - new_symbols)
    added_symbols = sorted(new_symbols - old_symbols)

    old_manifest = validate_component(old_root)
    new_manifest = validate_component(new_root)
    old_permissions = set(old_manifest.requested_permissions)
    new_permissions = set(new_manifest.requested_permissions)
    old_effects = set(old_manifest.declared_effects)
    new_effects = set(new_manifest.declared_effects)

    abi = "POTENTIAL_BREAKING_CHANGE" if removed_symbols else (
        "ADDITIVE_PUBLIC_SURFACE" if added_symbols else "NO_PUBLIC_SYMBOL_DELTA_DETECTED"
    )
    report = {
        "schema_version": 1,
        "component_id": component_id,
        "from": {"version": from_version, "source_sha256": old_record["source_sha256"]},
        "to": {"version": to_version, "source_sha256": new_record["source_sha256"]},
        "file_changes": {"added": added, "removed": removed, "modified": changed},
        "public_api": {
            "added_symbols": added_symbols,
            "removed_symbols": removed_symbols,
            "assessment": abi,
            "method": "textual Rust public-declaration scan; not compiler or ABI proof",
        },
        "requested_permissions": {
            "added": sorted(new_permissions - old_permissions),
            "removed": sorted(old_permissions - new_permissions),
        },
        "declared_effects": {
            "added": sorted(new_effects - old_effects),
            "removed": sorted(old_effects - new_effects),
        },
        "compatibility": {
            "source_digest_verified": True,
            "static_manifest_validation": "PASSED",
            "runtime_compatibility": "NOT_CHECKED",
            "binary_abi_compatibility": "NOT_CHECKED",
            "tests_executed": False,
            "build_performed": False,
            "permissions_granted": False,
            "component_code_executed": False,
        },
    }
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    report["report_sha256"] = hashlib.sha256(canonical).hexdigest()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare two registered ALPHA component revisions.")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--component-id", required=True)
    parser.add_argument("--from-version", required=True)
    parser.add_argument("--to-version", required=True)
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        result = compare_revisions(
            components_root=args.components_root, registry_path=args.registry,
            component_id=args.component_id, from_version=args.from_version,
            to_version=args.to_version)
    except (ComponentDiffError, RegistryError, ComponentValidationError, OSError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    print("Static comparison only: no build, test execution, installation, activation, or permission grant.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
