"""Verify real ALPHA component artifacts and emit hash-bound evidence.

This module is read-only: it never compiles, installs, activates or executes artifacts.
It supports ELF64 little-endian Linux objects and ar archives containing ELF objects.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import struct
from pathlib import Path

MAX_ARTIFACT_BYTES = 2 * 1024 * 1024 * 1024
TARGETS = {
    "x86_64-unknown-linux-gnu": (62, "x86_64"),
    "aarch64-unknown-linux-gnu": (183, "aarch64"),
}
AR_MAGIC = b"!<arch>\n"
ELF_MAGIC = b"\x7fELF"

class ArtifactError(ValueError):
    pass

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def _inside(root: Path, candidate: Path) -> Path:
    if root.is_symlink() or candidate.is_symlink():
        raise ArtifactError("Artifact root and file must not be symbolic links.")
    resolved_root = root.resolve(strict=True)
    resolved = candidate.resolve(strict=True)
    if not resolved_root.is_dir() or not resolved.is_file():
        raise ArtifactError("Artifact root must be a directory and artifact must be a regular file.")
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise ArtifactError("Artifact escapes the approved artifact root.") from exc
    info = resolved.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0 or info.st_size > MAX_ARTIFACT_BYTES:
        raise ArtifactError("Artifact is empty, non-regular, or exceeds the 2 GiB limit.")
    return resolved

def _elf_machine(data: bytes) -> int | None:
    if len(data) < 64 or data[:4] != ELF_MAGIC:
        return None
    if data[4] != 2 or data[5] != 1:
        raise ArtifactError("ELF object must be 64-bit little-endian.")
    return struct.unpack_from("<H", data, 18)[0]

def _verify_elf(path: Path, expected_machine: int) -> tuple[str, int]:
    with path.open("rb") as stream:
        header = stream.read(64)
    machine = _elf_machine(header)
    if machine is None:
        raise ArtifactError("Artifact is neither a supported ELF64 object nor an ar archive.")
    if machine != expected_machine:
        raise ArtifactError("ELF machine does not match the declared target triple.")
    return "elf64", 1

def _verify_ar(path: Path, expected_machine: int) -> tuple[str, int]:
    object_count = 0
    with path.open("rb") as stream:
        if stream.read(8) != AR_MAGIC:
            raise ArtifactError("Invalid ar archive magic.")
        while True:
            header = stream.read(60)
            if not header:
                break
            if len(header) != 60 or header[58:60] != b"`\\n":
                raise ArtifactError("Malformed ar archive member header.")
            try:
                size = int(header[48:58].decode("ascii").strip())
            except (UnicodeDecodeError, ValueError) as exc:
                raise ArtifactError("Malformed ar member size.") from exc
            if size < 0 or size > MAX_ARTIFACT_BYTES:
                raise ArtifactError("Invalid ar member size.")
            name = header[:16].decode("ascii", errors="replace").strip()
            prefix = stream.read(min(size, 64))
            if len(prefix) != min(size, 64):
                raise ArtifactError("Truncated ar archive member.")
            remaining = size - len(prefix)
            while remaining:
                chunk = stream.read(min(65536, remaining))
                if not chunk:
                    raise ArtifactError("Truncated ar archive member.")
                remaining -= len(chunk)
            if size & 1 and len(stream.read(1)) != 1:
                raise ArtifactError("Missing ar archive alignment byte.")
            if name in {"/", "/SYM64/", "//", "__.SYMDEF", "__.SYMDEF SORTED"}:
                continue
            machine = _elf_machine(prefix)
            if machine is None:
                continue
            if machine != expected_machine:
                raise ArtifactError("An object inside the archive has the wrong ELF machine.")
            object_count += 1
    if object_count == 0:
        raise ArtifactError("Archive contains no verifiable ELF object members.")
    return "ar-elf64", object_count
def verify_artifact(*, artifact_path: str | Path, artifact_root: str | Path,
                    component_id: str, version: str, source_sha256: str,
                    target_triple: str, abi_profile_sha256: str) -> dict:
    import re
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", component_id):
        raise ArtifactError("Invalid component ID.")
    if not version or len(version) > 32 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.+-" for c in version):
        raise ArtifactError("Invalid component version.")
    for label, value in (("source", source_sha256), ("ABI profile", abi_profile_sha256)):
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ArtifactError("Invalid " + label + " SHA-256.")
    if target_triple not in TARGETS:
        raise ArtifactError("Unsupported target triple.")
    artifact = _inside(Path(artifact_root).expanduser(), Path(artifact_path).expanduser())
    machine, architecture = TARGETS[target_triple]
    with artifact.open("rb") as stream:
        magic = stream.read(8)
    if magic[:4] == ELF_MAGIC:
        artifact_format, object_count = _verify_elf(artifact, machine)
    elif magic == AR_MAGIC:
        artifact_format, object_count = _verify_ar(artifact, machine)
    else:
        raise ArtifactError("Unsupported artifact format.")
    return {
        "schema_version": 1,
        "component_id": component_id,
        "version": version,
        "source_sha256": source_sha256,
        "target_triple": target_triple,
        "architecture": architecture,
        "artifact_format": artifact_format,
        "artifact_path": artifact.relative_to(Path(artifact_root).resolve(strict=True)).as_posix(),
        "artifact_size": artifact.stat().st_size,
        "artifact_sha256": _sha256(artifact),
        "verified_elf_objects": object_count,
        "abi_profile_sha256": abi_profile_sha256,
        "verification_scope": "format, ELF class, endianness, machine and artifact digest only; not symbol/layout ABI or signature verification",
        "build_executed": False,
        "artifact_executed": False,
        "installed": False,
    }

def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a built ALPHA component artifact without executing it.")
    parser.add_argument("artifact")
    parser.add_argument("--artifact-root", required=True)
    parser.add_argument("--id", required=True, dest="component_id")
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--target-triple", required=True)
    parser.add_argument("--abi-profile-sha256", required=True)
    args = parser.parse_args()
    try:
        report = verify_artifact(artifact_path=args.artifact, artifact_root=args.artifact_root,
            component_id=args.component_id, version=args.version, source_sha256=args.source_sha256,
            target_triple=args.target_triple, abi_profile_sha256=args.abi_profile_sha256)
    except (ArtifactError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("Verification only: no compilation, execution, installation, or activation.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())