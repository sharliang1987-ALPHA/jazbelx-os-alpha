"""Extract a previously verified ALPHA component package into private staging.

This module never installs, activates, grants permissions or executes package code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import tempfile
import zipfile
import uuid
from pathlib import Path, PurePosixPath

from alpha_component_approval import ApprovalError, _canonical_plan_digest

from alpha_component_package_inspector import (
    inspect_package,
    PackageInspectionError,
    MAX_PACKAGE_BYTES,
    MAX_SOURCE_BYTES,
    MAX_ARTIFACT_BYTES,
    MAX_EVIDENCE_BYTES,
    MAX_MANIFEST_BYTES,
)

MAX_STAGED_BYTES = MAX_PACKAGE_BYTES
MAX_STAGE_ENTRIES = 10_004


class StageError(ValueError):
    pass


def _hash_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _safe_root(path: str | Path) -> Path:
    root = Path(path).expanduser()
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise StageError("Staging root must be an existing absolute non-symlink directory.")
    info = root.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
        raise StageError("Staging root must not be group/world writable.")
    if info.st_uid not in {0, os.getuid()}:
        raise StageError("Staging root must be owned by root or the current user.")
    return root.resolve(strict=True)


def _write_entry(root_fd: int, name: str, source, limit: int) -> tuple[int, str]:
    posix = PurePosixPath(name)
    if not name or posix.is_absolute() or posix.as_posix() != name:
        raise StageError("Non-canonical package entry path.")
    parts = posix.parts
    if any(part in {"", ".", ".."} for part in parts):
        raise StageError("Unsafe package entry path.")
    directory_fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            try:
                os.mkdir(part, 0o700, dir_fd=directory_fd)
            except FileExistsError:
                pass
            next_fd = os.open(
                part, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                getattr(os, "O_NOFOLLOW", 0), dir_fd=directory_fd)
            os.close(directory_fd)
            directory_fd = next_fd
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(parts[-1], flags, 0o600, dir_fd=directory_fd)
        digest, total = hashlib.sha256(), 0
        try:
            with os.fdopen(fd, "wb", closefd=True) as output:
                while True:
                    chunk = source.read(min(1024 * 1024, limit + 1 - total))
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise StageError("Package entry expanded beyond its size limit.")
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
        except Exception:
            try:
                os.unlink(parts[-1], dir_fd=directory_fd)
            except OSError:
                pass
            raise
        os.chmod(parts[-1], 0o444, dir_fd=directory_fd, follow_symlinks=False)
        return total, digest.hexdigest()
    finally:
        os.close(directory_fd)


def stage_verified_package(*, package_path: str | Path, plan: dict,
                            staging_root: str | Path, transaction_id: str | None = None) -> dict:
    root = _safe_root(staging_root)
    package = Path(package_path).expanduser()
    if package.is_symlink() or not package.is_file():
        raise StageError("Package must be an existing regular non-symlink file.")
    try:
        inspection = inspect_package(str(package))
    except (PackageInspectionError, OSError, ValueError) as exc:
        raise StageError("Package structural inspection failed.") from exc
    if plan.get("status") != "READY_FOR_AUTHORIZED_TRANSACTION_REVIEW":
        raise StageError("Install plan is not in the reviewable state.")
    try:
        plan_digest = _canonical_plan_digest(plan)
    except (ApprovalError, ValueError) as exc:
        raise StageError("Install plan digest is invalid.") from exc
    if (plan.get("install_permitted") is not False or
            plan.get("permissions_granted") is not False or
            plan.get("activation_performed") is not False):
        raise StageError("Install plan contains an invalid authorization or activation state.")
    if inspection.get("package_sha256") != plan.get("package_sha256"):
        raise StageError("Package digest does not match the reviewed plan.")
    manifest = inspection.get("manifest")
    if not isinstance(manifest, dict):
        raise StageError("Package manifest is unavailable.")
    if manifest.get("component_id") != plan.get("component_id") or manifest.get("version") != plan.get("version"):
        raise StageError("Package identity does not match the reviewed plan.")
    if manifest.get("artifact_sha256") != plan.get("artifact_sha256") or manifest.get("source_sha256") != plan.get("source_sha256"):
        raise StageError("Package source or artifact digest does not match the reviewed plan.")

    if transaction_id is None:
        transaction_id = str(uuid.uuid4())
    try:
        parsed_transaction_id = uuid.UUID(transaction_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise StageError("Invalid staging transaction ID.") from exc
    if str(parsed_transaction_id) != transaction_id:
        raise StageError("Staging transaction ID must use canonical UUID form.")
    stage_dir = root / (".alpha-stage-" + transaction_id)
    try:
        os.mkdir(stage_dir, 0o700)
    except FileExistsError as exc:
        raise StageError("Staging directory already exists for this transaction.") from exc
    root_fd = os.open(stage_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
    expected: dict[str, tuple[int, str]] = {}
    staged_total = 0
    try:
        with zipfile.ZipFile(package, "r") as archive:
            infos = archive.infolist()
            if len(infos) > MAX_STAGE_ENTRIES:
                raise StageError("Package entry count exceeds staging limit.")
            for info in infos:
                mode = (info.external_attr >> 16) & 0xFFFF
                if info.is_dir() or info.flag_bits & 0x1 or info.compress_type != zipfile.ZIP_STORED:
                    raise StageError("Unsupported ZIP entry encountered during staging.")
                # ZIP producers may store only permission bits (e.g. 0o600)
                # without a Unix file-type field. Accept that portable form, but
                # reject any explicit type other than a regular file.
                file_type = stat.S_IFMT(mode)
                if stat.S_ISLNK(mode) or (file_type and file_type != stat.S_IFREG):
                    raise StageError("Non-regular ZIP entry encountered during staging.")
                name = info.filename
                if name == "META/manifest.json":
                    limit = MAX_MANIFEST_BYTES
                elif name.startswith("source/"):
                    limit = 4 * 1024 * 1024
                elif name == "payload/component.bin":
                    limit = MAX_ARTIFACT_BYTES
                elif name.startswith("evidence/"):
                    limit = MAX_EVIDENCE_BYTES
                else:
                    raise StageError("Unexpected package entry during staging.")
                if name in expected:
                    raise StageError("Duplicate package entry during staging.")
                with archive.open(info, "r") as source:
                    size, digest = _write_entry(root_fd, name, source, limit)
                if size != info.file_size:
                    raise StageError("Staged entry size differs from ZIP metadata.")
                staged_total += size
                if staged_total > MAX_STAGED_BYTES:
                    raise StageError("Total staged size exceeds policy.")
                expected[name] = (size, digest)
        if len(expected) != inspection["package_entries"]:
            raise StageError("Staged entry count differs from inspected package.")
        for name, (expected_size, expected_hash) in expected.items():
            path = stage_dir.joinpath(*PurePosixPath(name).parts)
            if path.is_symlink() or not path.is_file():
                raise StageError("Staged entry is not a regular file.")
            actual_size, actual_hash = _hash_file(path)
            if actual_size != expected_size or actual_hash != expected_hash:
                raise StageError("Staged file verification failed: " + name)
        artifact = stage_dir / "payload" / "component.bin"
        artifact_size, artifact_hash = _hash_file(artifact)
        if artifact_size != manifest["artifact_size"] or artifact_hash != manifest["artifact_sha256"]:
            raise StageError("Staged artifact does not match manifest.")
        inventory = {
            "schema_version": 1,
            "status": "STAGED_NOT_INSTALLED",
            "component_id": manifest["component_id"],
            "version": manifest["version"],
            "package_sha256": inspection["package_sha256"],
            "plan_sha256": plan_digest,
            "staging_path": str(stage_dir),
            "entry_count": len(expected),
            "total_bytes": staged_total,
            "entries": [
                {"path": name, "size": size, "sha256": digest}
                for name, (size, digest) in sorted(expected.items())
            ],
            "artifact_sha256": artifact_hash,
            "filesystem_modified": True,
            "permissions_granted": False,
            "activation_performed": False,
            "install_permitted": False,
        }
        canonical = json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode("utf-8")
        inventory["inventory_sha256"] = hashlib.sha256(canonical).hexdigest()
        return inventory
    except Exception:
        os.close(root_fd)
        root_fd = -1
        shutil.rmtree(stage_dir)
        raise
    finally:
        if root_fd >= 0:
            os.close(root_fd)


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage and hash-check an ALPHA package; never installs or activates.")
    parser.add_argument("package")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--staging-root", required=True)
    args = parser.parse_args()
    try:
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        result = stage_verified_package(package_path=args.package, plan=plan, staging_root=args.staging_root)
    except (StageError, OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Staging only: component remains inactive; no permissions granted and no code executed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
