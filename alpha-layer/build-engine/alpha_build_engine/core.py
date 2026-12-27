"""Fail-closed foundation for ALPHA OS native builds.

No build command is executed in this stage. A host subprocess is not a sandbox.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import hashlib
import os
import stat
import tomllib
from typing import Any


class EngineError(Exception):
    """Base build-engine error."""


class RegistryError(EngineError):
    """Invalid or incomplete toolchain registry."""


class IsolationUnavailable(EngineError):
    """No verified native isolation backend is available."""


@dataclass(frozen=True)
class Toolchain:
    name: str
    version: str
    executable: str
    executable_sha256: str
    archive_sha256: str
    sysroot: str
    sysroot_sha256: str
    target_triple: str


@dataclass(frozen=True)
class BuildPlan:
    target: str
    toolchain: str
    source: str
    output: str
    network: bool
    timeout_seconds: int


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_registry(path: Path) -> dict[str, Toolchain]:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"Cannot read toolchain registry: {exc}") from exc
    if raw.get("schema_version") != 1:
        raise RegistryError("Unsupported or missing registry schema_version")
    entries = raw.get("toolchains")
    if not isinstance(entries, dict):
        raise RegistryError("Registry must contain [toolchains]")
    result: dict[str, Toolchain] = {}
    for name, item in entries.items():
        if not isinstance(item, dict):
            raise RegistryError(f"Toolchain {name!r} must be a table")
        required = ("version", "executable", "executable_sha256", "archive_sha256", "sysroot", "sysroot_sha256", "target_triple")
        missing = [key for key in required if not item.get(key)]
        if missing:
            raise RegistryError(f"Toolchain {name!r} missing: {', '.join(missing)}")
        for key in ("executable_sha256", "archive_sha256", "sysroot_sha256"):
            value = item[key]
            if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
                raise RegistryError(f"Toolchain {name!r} has invalid {key}")
        if not isinstance(item["target_triple"], str) or not item["target_triple"]:
            raise RegistryError(f"Toolchain {name!r} has invalid target_triple")
        result[name] = Toolchain(name=name, **{key: item[key] for key in required})
    return result


def verify_toolchain(toolchain: Toolchain) -> None:
    executable = Path(toolchain.executable)
    if not executable.is_absolute() or executable.is_symlink() or not executable.is_file():
        raise RegistryError(f"Toolchain executable is not an installed regular absolute file: {executable}")
    if not os.access(executable, os.X_OK):
        raise RegistryError(f"Toolchain executable lacks execute permission: {executable}")
    if sha256_file(executable) != toolchain.executable_sha256:
        raise RegistryError(f"Executable hash mismatch for {toolchain.name}")
    sysroot = Path(toolchain.sysroot)
    if not sysroot.is_absolute() or sysroot.is_symlink() or not sysroot.is_dir():
        raise RegistryError(f"Toolchain sysroot is unavailable or unsafe: {sysroot}")
    tree = hashlib.sha256()
    for entry in sorted(sysroot.rglob("*"), key=lambda p: p.relative_to(sysroot).as_posix()):
        relative = entry.relative_to(sysroot).as_posix()
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise RegistryError(f"Symlink in toolchain sysroot: {relative}")
        if stat.S_ISDIR(info.st_mode):
            tree.update(b"D" + relative.encode("utf-8") + b"\0")
        elif stat.S_ISREG(info.st_mode):
            tree.update(b"F" + relative.encode("utf-8") + b"\0")
            tree.update(str(info.st_size).encode("ascii") + b"\0")
            tree.update(bytes.fromhex(sha256_file(entry)))
        else:
            raise RegistryError(f"Special file in toolchain sysroot: {relative}")
    if tree.hexdigest() != toolchain.sysroot_sha256:
        raise RegistryError(f"Sysroot hash mismatch for {toolchain.name}")


def create_plan(config: dict[str, Any], registry: dict[str, Toolchain]) -> BuildPlan:
    target, toolchain_name, source, output = (
        config.get("target"), config.get("toolchain"), config.get("source"), config.get("output")
    )
    timeout = config.get("timeout_seconds", 1800)
    network = config.get("network", False)
    if not all(isinstance(value, str) and value.strip()
               for value in (target, toolchain_name, source, output)):
        raise EngineError("target, toolchain, source and output must be non-empty strings")
    if toolchain_name not in registry:
        raise RegistryError(f"Unknown or unregistered toolchain: {toolchain_name}")
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 86400:
        raise EngineError("timeout_seconds must be an integer from 1 to 86400")
    if network is not False:
        raise EngineError("Network access is denied; no opt-out is implemented")
    return BuildPlan(target, toolchain_name, source, output, network, timeout)


class NativeBuildRunner:
    """Execution boundary; locked until the Linux isolation backend is verified."""
    def __init__(self, isolation_backend: object | None = None):
        self._isolation_backend = isolation_backend

    def run(self, plan: BuildPlan) -> None:
        del plan
        backend = self._isolation_backend
        if backend is None or not getattr(backend, "verified", False):
            raise IsolationUnavailable(
                "Execution blocked: verified namespaces+cgroups v2+seccomp backend required"
            )
        raise IsolationUnavailable("Isolation backend contract is not implemented; refusing host execution")
