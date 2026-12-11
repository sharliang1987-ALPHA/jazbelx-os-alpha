#!/usr/bin/env python3
"""Explicit, read-only inspection of an already-mounted Linux root filesystem.

No automounting, block-device access, file execution, or writes. Only the
standard /etc/os-release metadata file is read, through no-follow directory
file descriptors, after an explicit CLI confirmation and mountinfo RO check.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any

MOUNTINFO = Path(os.environ.get("ALPHA_INSPECT_MOUNTINFO", "/proc/self/mountinfo"))
MAX_OS_RELEASE = 16 * 1024
DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
FILE_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)


def unescape_mount(value: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), value)


def read_mount_entries(path: Path = MOUNTINFO) -> list[dict[str, Any]]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    entries: list[dict[str, Any]] = []
    for line in raw.splitlines():
        fields = line.split()
        try:
            separator = fields.index("-")
            mountpoint = unescape_mount(fields[4])
            mount_options = fields[5].split(",")
            entries.append({
                "mountpoint": mountpoint,
                "major_minor": fields[2],
                "filesystem": fields[separator + 1],
                "source": unescape_mount(fields[separator + 2]),
                "read_only": "ro" in mount_options,
            })
        except (ValueError, IndexError):
            continue
    return entries


def open_directory_chain(root: str, mountpoint: str) -> int:
    """Open each path component relative to a dirfd, refusing symlinks."""
    if not os.path.isabs(mountpoint) or any(part in {".", ".."} for part in mountpoint.split("/")):
        raise ValueError("La ruta de montaje debe ser absoluta y no contener segmentos relativos.")
    root_fd = os.open(root, DIR_FLAGS)
    current_fd = root_fd
    try:
        for component in (part for part in mountpoint.split("/") if part):
            next_fd = os.open(component, DIR_FLAGS, dir_fd=current_fd)
            if current_fd != root_fd:
                os.close(current_fd)
            current_fd = next_fd
        if current_fd == root_fd:
            return os.dup(root_fd)
        result = current_fd
        current_fd = -1
        return result
    finally:
        if current_fd not in (-1, root_fd):
            os.close(current_fd)
        os.close(root_fd)


def read_os_release(root_fd: int) -> dict[str, str]:
    etc_fd = os.open("etc", DIR_FLAGS, dir_fd=root_fd)
    try:
        fd = os.open("os-release", FILE_FLAGS, dir_fd=etc_fd)
        try:
            metadata = os.fstat(fd)
            if not stat.S_ISREG(metadata.st_mode):
                raise ValueError("/etc/os-release no es un archivo regular.")
            if metadata.st_size > MAX_OS_RELEASE:
                raise ValueError("/etc/os-release supera el límite de lectura.")
            chunks: list[bytes] = []
            remaining = MAX_OS_RELEASE + 1
            while remaining:
                chunk = os.read(fd, min(4096, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            if len(raw) > MAX_OS_RELEASE:
                raise ValueError("/etc/os-release supera el límite de lectura.")
        finally:
            os.close(fd)
    finally:
        os.close(etc_fd)

    # Parse data; never source or execute shell syntax from the inspected disk.
    values: dict[str, str] = {}
    for line in raw.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def inspect_mount(
    mountpoint: str,
    confirm: bool = False,
    entries: list[dict[str, Any]] | None = None,
    root: str = "/",
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "schema_version": 1,
        "product": "ALPHA OS",
        "phase": "explicit-existing-os-inspection",
        "mountpoint": mountpoint,
        "status": "not-inspected",
        "operating_system": "not-determined",
        "confidence": "none",
        "evidence": [],
        "safety": {
            "explicit_confirmation": bool(confirm),
            "existing_mount_only": True,
            "mount_read_only_required": True,
            "block_devices_opened": False,
            "automount": False,
            "file_execution": False,
            "writes": False,
        },
    }
    if not confirm:
        result["status"] = "confirmation-required"
        result["reason"] = "La inspección requiere confirmación explícita del usuario."
        return result
    current_entries = entries if entries is not None else read_mount_entries()
    matches = [item for item in current_entries if item.get("mountpoint") == mountpoint]
    if not matches:
        result["status"] = "not-mounted"
        result["reason"] = "La ruta no aparece como punto de montaje activo; no se intentará montar."
        return result
    if not all(item.get("read_only") is True for item in matches):
        result["status"] = "read-only-mount-required"
        result["reason"] = "El montaje no está confirmado como solo lectura."
        return result
    result["evidence"] = [{
        "filesystem": item.get("filesystem"),
        "source": item.get("source"),
        "major_minor": item.get("major_minor"),
        "mount_read_only": True,
    } for item in matches]
    root_fd = None
    try:
        root_fd = open_directory_chain(root, mountpoint)
        values = read_os_release(root_fd)
    except (OSError, ValueError) as error:
        result["status"] = "metadata-unavailable"
        result["reason"] = str(error)
        return result
    finally:
        if root_fd is not None:
            os.close(root_fd)

    distro_id = values.get("ID", "").strip().lower()
    pretty_name = values.get("PRETTY_NAME", "").strip()
    if not distro_id and not pretty_name:
        result["status"] = "unrecognized"
        result["reason"] = "No se encontró identidad Linux reconocible en /etc/os-release."
        return result
    result.update({
        "status": "identified-linux",
        "operating_system": "linux",
        "distribution_id": distro_id or "unknown",
        "distribution_name": pretty_name or distro_id or "Linux",
        "version_id": values.get("VERSION_ID", ""),
        "id_like": values.get("ID_LIKE", ""),
        "confidence": "high" if distro_id else "medium",
        "evidence": result["evidence"] + ["/etc/os-release leído como datos; no ejecutado."],
    })
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspección explícita y de solo lectura de un sistema Linux ya montado.")
    parser.add_argument("--mountpoint", required=True, help="Punto de montaje ya activo.")
    parser.add_argument("--confirm-read-only-inspection", action="store_true",
                        help="Confirma que autorizas leer /etc/os-release en ese montaje.")
    args = parser.parse_args()
    result = inspect_mount(args.mountpoint, confirm=args.confirm_read_only_inspection)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    # A completed inspection is a successful command even when identity is unknown.
    # Callers must consume the structured status instead of treating uncertainty as a crash.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
