"""Create deterministic, non-installing ALPHA component packages."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import tempfile
import zipfile
from pathlib import Path

from alpha_component_registry import list_components, _tree_digest
from alpha_component_validate import validate_component
from alpha_component_artifact import verify_artifact, ArtifactError

MAX_FILES = 10_000
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024 * 1024
MAX_EVIDENCE_BYTES = 1024 * 1024
PACKAGE_SCHEMA = 1


class PackageError(ValueError):
    pass


def _load_json(path: Path, limit: int) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise PackageError("Evidence must be a bounded regular non-symlink file: " + path.name)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackageError("Invalid UTF-8 JSON evidence: " + path.name) from exc
    if not isinstance(value, dict):
        raise PackageError("Evidence must be a JSON object: " + path.name)
    return value


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_file(root: Path, path: Path) -> Path:
    if path.is_symlink():
        raise PackageError("Symbolic links are not accepted in component packages.")
    resolved = path.resolve(strict=True)
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise PackageError("Package input escapes its approved root.") from exc
    if not resolved.is_file() or not stat.S_ISREG(resolved.stat().st_mode):
        raise PackageError("Package inputs must be regular files.")
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise PackageError("Unsafe package-relative path.")
    return resolved


def build_package(*, component_dir: str | Path, components_root: str | Path,
                  registry_path: str | Path, artifact_path: str | Path,
                  artifact_evidence_path: str | Path, build_record_path: str | Path,
                  output_path: str | Path) -> dict:
    supplied_root = Path(components_root).expanduser()
    supplied_project = Path(component_dir).expanduser()
    if supplied_root.is_symlink() or supplied_project.is_symlink():
        raise PackageError("Component and components roots must not be symbolic links.")
    root = supplied_root.resolve(strict=True)
    project = supplied_project.resolve(strict=True)
    if not root.is_dir() or not project.is_dir():
        raise PackageError("Component and components roots must be directories.")
    try:
        relative_project = project.relative_to(root).as_posix()
    except ValueError as exc:
        raise PackageError("Component project is outside the approved components root.") from exc

    report = validate_component(project)
    source_digest, source_count, source_bytes = _tree_digest(project)
    matches = [
        r for r in list_components(registry_path)
        if r["component_id"] == report.component_id
        and r["version"] == report.version
        and r["relative_path"] == relative_project
        and r["source_sha256"] == source_digest
    ]
    if len(matches) != 1:
        raise PackageError("Exact component identity and current source digest are not registered.")

    artifact_evidence_path = Path(artifact_evidence_path).expanduser()
    build_record_path = Path(build_record_path).expanduser()
    artifact_path = Path(artifact_path).expanduser()
    if artifact_path.is_symlink() or artifact_path.parent.is_symlink():
        raise PackageError("Artifact and its immediate parent must not be symbolic links.")
    artifact_evidence = _load_json(artifact_evidence_path, MAX_EVIDENCE_BYTES)
    build_record = _load_json(build_record_path, MAX_EVIDENCE_BYTES)
    artifact_root = artifact_path.parent.resolve(strict=True)
    artifact = _safe_file(artifact_root, artifact_path)
    artifact_size = artifact.stat().st_size
    if artifact_size <= 0 or artifact_size > MAX_ARTIFACT_BYTES:
        raise PackageError("Artifact size is invalid or exceeds 2 GiB.")
    artifact_digest = _hash(artifact)
    if artifact_evidence.get("target_triple") not in {"x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"}:
        raise PackageError("Artifact evidence declares an unsupported target triple.")
    if artifact_evidence.get("artifact_format") not in {"elf64", "ar-elf64"}:
        raise PackageError("Artifact evidence declares an unsupported format.")
    for key in ("source_sha256", "artifact_sha256", "abi_profile_sha256"):
        value = artifact_evidence.get(key)
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise PackageError("Artifact evidence has an invalid " + key)
    if artifact_evidence.get("build_executed") is not False:
        raise PackageError("Artifact verifier must attest that it did not build the artifact.")
    try:
        verified_artifact = verify_artifact(
            artifact_path=artifact, artifact_root=artifact_root,
            component_id=report.component_id, version=report.version,
            source_sha256=source_digest,
            target_triple=artifact_evidence["target_triple"],
            abi_profile_sha256=artifact_evidence["abi_profile_sha256"],
        )
    except (ArtifactError, OSError, ValueError) as exc:
        raise PackageError("Native artifact verification failed: " + str(exc)) from exc
    if verified_artifact["artifact_sha256"] != artifact_digest:
        raise PackageError("Artifact digest changed during independent verification.")
    if verified_artifact["artifact_format"] != artifact_evidence.get("artifact_format"):
        raise PackageError("Artifact format does not match independently verified bytes.")

    expected = {
        "schema_version": 1, "component_id": report.component_id,
        "version": report.version, "source_sha256": source_digest,
        "artifact_sha256": artifact_digest, "artifact_size": artifact_size,
    }
    for key, value in expected.items():
        if artifact_evidence.get(key) != value:
            raise PackageError("Artifact evidence mismatch: " + key)
    for key, value in {
        "component_id": report.component_id, "version": report.version,
        "source_sha256": source_digest, "artifact_sha256": artifact_digest,
    }.items():
        if build_record.get(key) != value:
            raise PackageError("Build record mismatch: " + key)
    if build_record.get("schema_version") != 1:
        raise PackageError("Unsupported build record schema.")
    for key in ("build_executed", "isolation_verified", "toolchain_verified"):
        if build_record.get(key) is not True:
            raise PackageError("Build record does not attest " + key)
    for key in ("target_triple", "abi_profile_sha256"):
        if build_record.get(key) != artifact_evidence.get(key):
            raise PackageError("Build record mismatch: " + key)
    if artifact_evidence.get("artifact_executed") is not False or artifact_evidence.get("installed") is not False:
        raise PackageError("Artifact verifier evidence must attest no execution or installation.")
    toolchain_digest = build_record.get("toolchain_sha256")
    if not isinstance(toolchain_digest, str) or len(toolchain_digest) != 64 or any(c not in "0123456789abcdef" for c in toolchain_digest):
        raise PackageError("Build record toolchain digest is invalid.")

    source_files = []
    total_source = 0
    for item in sorted(project.rglob("*"), key=lambda p: p.relative_to(project).as_posix()):
        if item.is_symlink():
            raise PackageError("Component tree contains a symbolic link.")
        if not item.is_file():
            continue
        rel = item.relative_to(project).as_posix()
        if item.suffix not in {".rs", ".toml"} and item.name != "Cargo.lock":
            continue
        checked = _safe_file(project, item)
        size = checked.stat().st_size
        if size > 4 * 1024 * 1024:
            raise PackageError("A source file exceeds 4 MiB.")
        total_source += size
        if total_source > MAX_SOURCE_BYTES:
            raise PackageError("Source package exceeds 64 MiB.")
        source_files.append(("source/" + rel, checked))
    if len(source_files) != source_count or total_source != source_bytes or len(source_files) > MAX_FILES:
        raise PackageError("Source inventory changed during package preparation.")

    package_manifest = {
        "schema_version": PACKAGE_SCHEMA, "component_id": report.component_id,
        "name": report.name, "version": report.version, "kind": report.kind,
        "api_version": report.api_version, "source_sha256": source_digest,
        "source_file_count": source_count, "source_bytes": source_bytes,
        "target_triple": artifact_evidence["target_triple"],
        "artifact_format": artifact_evidence["artifact_format"],
        "artifact_size": artifact_size, "artifact_sha256": artifact_digest,
        "abi_profile_sha256": artifact_evidence["abi_profile_sha256"],
        "toolchain_sha256": toolchain_digest, "artifact_path": "payload/component.bin",
        "evidence": {"artifact": "evidence/artifact.json", "build_record": "evidence/build_record.json"},
        "package_state": "PREPARED_NOT_INSTALLED",
        "permissions_granted": False, "activation_performed": False,
    }
    manifest_bytes = (json.dumps(package_manifest, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    output = Path(output_path).expanduser()
    if output.exists() or output.is_symlink():
        raise PackageError("Output already exists; refusing to overwrite.")
    if output.parent.is_symlink():
        raise PackageError("Output parent must not be a symbolic link.")
    output_parent = output.parent.resolve(strict=True)
    if not output_parent.is_dir():
        raise PackageError("Output parent must be an existing non-symlink directory.")
    if output.resolve(strict=False).is_relative_to(project):
        raise PackageError("Package output must be outside the component source tree.")

    fd, temporary = tempfile.mkstemp(prefix=".alpha-package-", suffix=".zip", dir=str(output_parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            entries = list(source_files)
            entries.extend([
                ("payload/component.bin", artifact),
                ("evidence/artifact.json", artifact_evidence_path),
                ("evidence/build_record.json", build_record_path),
            ])
            entries.sort(key=lambda entry: entry[0])
            names = [name for name, _ in entries] + ["META/manifest.json"]
            if len(names) != len(set(names)) or len(names) > MAX_FILES + 4:
                raise PackageError("Package contains duplicate paths or too many files.")
            for name, file_path in entries:
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                with file_path.open("rb") as stream, archive.open(info, "w") as target:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        target.write(chunk)
            info = zipfile.ZipInfo("META/manifest.json", date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, manifest_bytes)
        with open(temporary, "rb") as stream:
            os.fsync(stream.fileno())
        package_digest = _hash(Path(temporary))
        os.replace(temporary, output)
        directory_fd = os.open(output_parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass

    return {
        "status": "PACKAGE_PREPARED", "path": str(output), "sha256": package_digest,
        "component_id": report.component_id, "version": report.version,
        "source_sha256": source_digest, "artifact_sha256": artifact_digest,
        "package_bytes": output.stat().st_size, "package_entries": source_count + 4,
        "permissions_granted": False, "installed": False, "activated": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a deterministic ALPHA component package without installing it.")
    parser.add_argument("component_dir")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--artifact", required=True)
    parser.add_argument("--artifact-evidence", required=True)
    parser.add_argument("--build-record", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        result = build_package(
            component_dir=args.component_dir, components_root=args.components_root,
            registry_path=args.registry, artifact_path=args.artifact,
            artifact_evidence_path=args.artifact_evidence,
            build_record_path=args.build_record, output_path=args.output,
        )
    except (PackageError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Package only: no install, activation, execution or permission grant.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
