"""Validate a manually staged offline toolchain bundle and emit registry metadata.

No downloads, archive extraction, installation, shell commands, or compilation occur here.
The caller must stage the archive and extracted sysroot from a trusted source.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
import tomllib
from pathlib import Path

MAX_MANIFEST_BYTES = 32 * 1024
HEX64 = re.compile(r"^[0-9a-f]{64}$")
TOOLCHAIN_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")


class ProvisionError(ValueError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_sha256(root: Path) -> str:
    """Hash a deterministic tree; reject links and special files."""
    if root.is_symlink() or not root.is_dir():
        raise ProvisionError("Sysroot must be a real directory, not a symlink.")
    digest = hashlib.sha256()
    entries = sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix())
    for entry in entries:
        relative = entry.relative_to(root).as_posix()
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ProvisionError(f"Symlink in sysroot is not allowed: {relative}")
        if stat.S_ISDIR(info.st_mode):
            kind = b"D"
            digest.update(kind + relative.encode("utf-8") + b"\0")
        elif stat.S_ISREG(info.st_mode):
            kind = b"F"
            file_hash = bytes.fromhex(sha256_file(entry))
            digest.update(kind + relative.encode("utf-8") + b"\0")
            digest.update(str(info.st_size).encode("ascii") + b"\0" + file_hash)
        else:
            raise ProvisionError(f"Special file in sysroot is not allowed: {relative}")
    return digest.hexdigest()


def _safe_file(root: Path, relative: str, label: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ProvisionError(f"{label} must be a non-empty relative path.")
    candidate = root / relative
    cursor = root
    for part in Path(relative).parts:
        if part in {"", ".", ".."}:
            raise ProvisionError(f"{label} contains an unsafe path component.")
        cursor = cursor / part
        if cursor.is_symlink():
            raise ProvisionError(f"{label} path contains a symbolic link.")
    if not candidate.is_file():
        raise ProvisionError(f"{label} must point to a regular file.")
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root.resolve(strict=True))
    except ValueError as exc:
        raise ProvisionError(f"{label} escapes the staged bundle.") from exc
    return resolved


def validate_bundle(bundle_dir: str | Path, manifest_path: str | Path) -> dict:
    supplied = Path(bundle_dir).expanduser()
    if supplied.is_symlink():
        raise ProvisionError("Bundle directory must not be a symlink.")
    bundle = supplied.resolve(strict=True)
    if not bundle.is_dir():
        raise ProvisionError("Bundle path must be a directory.")
    manifest = Path(manifest_path).expanduser()
    if manifest.is_symlink() or not manifest.is_file():
        raise ProvisionError("Manifest must be a regular non-symlink file.")
    raw = manifest.read_bytes()
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ProvisionError("Manifest exceeds 32 KiB.")
    try:
        data = tomllib.loads(raw.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ProvisionError("Manifest must be valid UTF-8 TOML.") from exc
    expected = {
        "schema_version", "toolchain_id", "version", "target_triple",
        "archive", "archive_sha256", "executable", "executable_sha256",
        "sysroot", "sysroot_sha256",
    }
    if set(data) != expected:
        raise ProvisionError("Manifest has missing or unsupported keys.")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ProvisionError("Unsupported manifest schema.")
    if not isinstance(data["toolchain_id"], str) or not TOOLCHAIN_ID.fullmatch(data["toolchain_id"]):
        raise ProvisionError("Invalid toolchain_id.")
    for key in ("version", "target_triple"):
        if not isinstance(data[key], str) or not data[key] or len(data[key]) > 128:
            raise ProvisionError(f"Invalid {key}.")
    for key in ("archive_sha256", "executable_sha256", "sysroot_sha256"):
        if not isinstance(data[key], str) or not HEX64.fullmatch(data[key]):
            raise ProvisionError(f"Invalid {key}.")
    archive = _safe_file(bundle, data["archive"], "archive")
    executable = _safe_file(bundle, data["executable"], "executable")
    sysroot_rel = data["sysroot"]
    if not isinstance(sysroot_rel, str) or not sysroot_rel or Path(sysroot_rel).is_absolute():
        raise ProvisionError("sysroot must be a relative path.")
    sysroot = bundle / sysroot_rel
    if sysroot.is_symlink() or not sysroot.is_dir():
        raise ProvisionError("sysroot must be a real directory.")
    try:
        sysroot.resolve(strict=True).relative_to(bundle)
    except ValueError as exc:
        raise ProvisionError("sysroot escapes the staged bundle.") from exc
    archive_hash = sha256_file(archive)
    executable_hash = sha256_file(executable)
    sysroot_hash = tree_sha256(sysroot)
    actual = {
        "archive_sha256": archive_hash,
        "executable_sha256": executable_hash,
        "sysroot_sha256": sysroot_hash,
    }
    for key, value in actual.items():
        if value != data[key]:
            raise ProvisionError(f"{key} mismatch.")
    if not os.access(executable, os.X_OK):
        raise ProvisionError("Compiler executable lacks execute permission.")
    return {
        "schema_version": 1,
        "toolchain_id": data["toolchain_id"],
        "version": data["version"],
        "target_triple": data["target_triple"],
        "archive_sha256": archive_hash,
        "executable_sha256": executable_hash,
        "sysroot_sha256": sysroot_hash,
        "executable": str(executable),
        "sysroot": str(sysroot.resolve(strict=True)),
        "verified": True,
        "downloaded": False,
        "extracted": False,
        "installed": False,
        "build_executed": False,
    }


def write_registry_entry(registry_path: str | Path, result: dict) -> None:
    """Atomically append/replace one toolchain entry; reject malformed existing TOML."""
    path = Path(registry_path).expanduser()
    if path.is_symlink():
        raise ProvisionError("Toolchain registry must not be a symlink.")
    if path.exists():
        try:
            current = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise ProvisionError("Existing toolchain registry is invalid.") from exc
    else:
        current = {"schema_version": 1, "toolchains": {}}
    if current.get("schema_version") != 1 or not isinstance(current.get("toolchains"), dict):
        raise ProvisionError("Existing toolchain registry schema is invalid.")
    toolchains = dict(current["toolchains"])
    toolchains[result["toolchain_id"]] = {
        "version": result["version"],
        "executable": result["executable"],
        "executable_sha256": result["executable_sha256"],
        "archive_sha256": result["archive_sha256"],
        "sysroot": result["sysroot"],
        "sysroot_sha256": result["sysroot_sha256"],
        "target_triple": result["target_triple"],
    }
    lines = ["schema_version = 1", ""]
    for name in sorted(toolchains):
        item = toolchains[name]
        if set(item) != {"version", "executable", "executable_sha256", "archive_sha256", "sysroot", "sysroot_sha256", "target_triple"}:
            raise ProvisionError(f"Existing toolchain {name!r} has unsupported fields.")
        lines.append(f"[toolchains.{name}]")
        for key in ("version", "executable", "executable_sha256", "archive_sha256", "sysroot", "sysroot_sha256", "target_triple"):
            value = item[key]
            if not isinstance(value, str) or "\n" in value or '"' in value or "\\" in value:
                raise ProvisionError(f"Unsafe TOML string in toolchain {name!r}.")
            lines.append(f'{key} = "{value}"')
        lines.append("")
    payload = "\n".join(lines).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise ProvisionError("Registry parent must not be a symlink.")
    fd, temp_name = tempfile.mkstemp(prefix=".alpha-toolchains-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
        dfd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a staged offline ALPHA toolchain bundle.")
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--registry")
    args = parser.parse_args()
    try:
        result = validate_bundle(args.bundle, args.manifest)
        if args.registry:
            write_registry_entry(args.registry, result)
    except (ProvisionError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Verification only: no download, extraction, installation, compilation, or execution.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
