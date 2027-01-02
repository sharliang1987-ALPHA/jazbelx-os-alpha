"""Read-only inventory of registered ALPHA build toolchains.

This module never executes a compiler, searches PATH, downloads, installs, or
modifies the registry. A registry entry is a declaration, not a trust anchor.
"""
from __future__ import annotations

from pathlib import Path
from .core import EngineError, RegistryError, load_registry, verify_toolchain


def inspect_toolchains(registry_path: str | Path) -> dict:
    path = Path(registry_path)
    try:
        registry = load_registry(path)
    except EngineError as exc:
        return {
            "schema_version": 1,
            "registry_status": "invalid_or_unavailable",
            "toolchain_count": 0,
            "toolchains": [],
            "compiler_execution_performed": False,
            "build_execution_permitted": False,
            "error": str(exc),
        }

    entries = []
    for name in sorted(registry):
        item = registry[name]
        try:
            verify_toolchain(item)
            status = "integrity_verified"
            reason = None
        except (RegistryError, OSError) as exc:
            status = "declared_but_unverified"
            reason = str(exc)
        entries.append({
            "id": item.name,
            "version": item.version,
            "target_triple": item.target_triple,
            "status": status,
            "executable_path": item.executable,
            "sysroot_path": item.sysroot,
            "executable_sha256": item.executable_sha256,
            "archive_sha256": item.archive_sha256,
            "sysroot_sha256": item.sysroot_sha256,
            "reason": reason,
        })

    return {
        "schema_version": 1,
        "registry_status": "valid",
        "toolchain_count": len(entries),
        "toolchains": entries,
        "compiler_execution_performed": False,
        "build_execution_permitted": False,
        "note": "Integrity verification is not provenance authentication or build authorization.",
    }
