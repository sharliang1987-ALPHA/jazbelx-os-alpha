"""Create a deterministic, non-executing BUILD ENGINE request for a component.

The request is an authorization-neutral proposal. It cannot compile, execute,
install, activate, load a component, or grant requested capabilities.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

_BUILD_ENGINE_ROOT = Path(__file__).resolve().parents[1] / "build-engine"
if str(_BUILD_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_BUILD_ENGINE_ROOT))

from alpha_component_validate import validate_component, ComponentValidationError
from alpha_build_engine.core import load_registry, verify_toolchain, RegistryError

HEX64 = re.compile(r"^[0-9a-f]{64}$")


class BuildRequestError(ValueError):
    pass


def _canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _source_digest(project: Path) -> tuple[str, int, int]:
    digest = hashlib.sha256()
    count = total = 0
    for item in sorted(project.rglob("*"), key=lambda p: p.relative_to(project).as_posix()):
        if item.is_symlink():
            raise BuildRequestError("Component project contains a symbolic link.")
        if not item.is_file() or (item.suffix not in {".rs", ".toml"} and item.name != "Cargo.lock"):
            continue
        relative = item.relative_to(project).as_posix()
        fd = os.open(item, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |
                     getattr(os, "O_CLOEXEC", 0))
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4 * 1024 * 1024:
                raise BuildRequestError(f"Unsafe or oversized source file: {relative}")
            file_hash = hashlib.sha256()
            size = 0
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                total += len(chunk)
                file_hash.update(chunk)
            if size != info.st_size:
                raise BuildRequestError(f"Source changed during hashing: {relative}")
            digest.update(relative.encode("utf-8") + b"\0")
            digest.update(str(size).encode("ascii") + b"\0")
            digest.update(file_hash.digest())
            count += 1
        finally:
            os.close(fd)
    if count == 0:
        raise BuildRequestError("Component project has no source files.")
    return digest.hexdigest(), count, total


def create_build_request(*, project_dir: str | Path, toolchain_registry: str | Path,
                         toolchain_name: str, output_root: str | Path) -> dict:
    supplied = Path(project_dir).expanduser()
    if not supplied.is_absolute() or supplied.is_symlink() or not supplied.is_dir():
        raise BuildRequestError("Project directory must be an existing absolute non-symlink directory.")
    project = supplied.resolve(strict=True)
    try:
        report = validate_component(project)
    except (ComponentValidationError, OSError, ValueError) as exc:
        raise BuildRequestError("Component static validation failed.") from exc

    registry_path = Path(toolchain_registry).expanduser()
    if not registry_path.is_absolute() or registry_path.is_symlink() or not registry_path.is_file():
        raise BuildRequestError("Toolchain registry must be an existing absolute regular file.")
    try:
        registry = load_registry(registry_path)
    except (RegistryError, OSError, ValueError) as exc:
        raise BuildRequestError("Toolchain registry is invalid.") from exc
    if toolchain_name not in registry:
        raise BuildRequestError("Requested toolchain is not registered; build remains blocked.")
    toolchain = registry[toolchain_name]
    try:
        verify_toolchain(toolchain)
    except (RegistryError, OSError, ValueError) as exc:
        raise BuildRequestError("Registered toolchain failed integrity verification.") from exc
    if toolchain.target_triple != "x86_64-unknown-linux-gnu" and not re.fullmatch(
        r"[a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+(?:-[a-z0-9_]+)*", toolchain.target_triple
    ):
        raise BuildRequestError("Toolchain target triple is invalid.")

    output_arg = Path(output_root).expanduser()
    if not output_arg.is_absolute() or output_arg.is_symlink() or not output_arg.is_dir():
        raise BuildRequestError("Build output root must be an existing absolute non-symlink directory.")
    output = output_arg.resolve(strict=True)
    if output == project or project in output.parents:
        raise BuildRequestError("Build output root must not be inside the component source tree.")
    source_hash, source_files, source_bytes = _source_digest(project)
    request = {
        "schema_version": 1,
        "component": {
            "component_id": report.component_id,
            "name": report.name,
            "version": report.version,
            "kind": report.kind,
            "api_version": report.api_version,
        },
        "source": {
            "absolute_path": str(project),
            "sha256": source_hash,
            "file_count": source_files,
            "total_bytes": source_bytes,
        },
        "toolchain": {
            "name": toolchain.name,
            "version": toolchain.version,
            "target_triple": toolchain.target_triple,
            "executable_sha256": toolchain.executable_sha256,
            "sysroot_sha256": toolchain.sysroot_sha256,
            "archive_sha256": toolchain.archive_sha256,
        },
        "output": {
            "root": str(output),
            "artifact_name": f"{report.component_id.replace('.', '-')}-{report.version}.rlib",
        },
        "network": False,
        "requested_permissions": list(report.requested_permissions),
        "state": "BUILD_PENDING",
        "execution_authorized": False,
        "permissions_granted": False,
        "component_loaded": False,
        "limitations": [
            "Request generation only; no compiler invocation.",
            "Native isolated build backend is not implemented or verified.",
            "Requested permissions are declarations, not grants.",
        ],
    }
    request["request_sha256"] = hashlib.sha256(_canonical(request)).hexdigest()
    return request


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare a deterministic ALPHA component build request.")
    parser.add_argument("project_dir")
    parser.add_argument("--toolchain-registry", required=True)
    parser.add_argument("--toolchain", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--request-output")
    args = parser.parse_args()
    try:
        result = create_build_request(
            project_dir=args.project_dir,
            toolchain_registry=args.toolchain_registry,
            toolchain_name=args.toolchain,
            output_root=args.output_root,
        )
    except (BuildRequestError, OSError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.request_output:
        target = Path(args.request_output).expanduser()
        if not target.is_absolute() or target.is_symlink():
            parser.error("Request output must be an absolute non-symlink path.")
        target.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    print("BUILD_PENDING only: no compilation, execution, installation, activation, or permission grant.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
