#!/usr/bin/env python3
"""Validate that an EFI fallback loader is a PE32+ x86-64 EFI application."""
from pathlib import Path
import struct
import sys

PE_SIGNATURE = bytes((0x50, 0x45, 0x00, 0x00))
IMAGE_FILE_MACHINE_AMD64 = 0x8664
PE32_PLUS_MAGIC = 0x020B
EFI_APPLICATION_SUBSYSTEM = 10


def inspect_pe(data: bytes) -> tuple[int, int, int]:
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError("missing DOS MZ header")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset < 64 or pe_offset + 24 > len(data):
        raise ValueError("PE header offset is outside the file")
    if data[pe_offset:pe_offset + 4] != PE_SIGNATURE:
        raise ValueError("invalid PE signature")
    machine, sections, _timestamp, _symbols, _symbol_count, optional_size, _characteristics = struct.unpack_from(
        "<HHIIIHH", data, pe_offset + 4
    )
    optional = pe_offset + 24
    if optional_size < 70 or optional + optional_size > len(data):
        raise ValueError("truncated PE optional header")
    magic = struct.unpack_from("<H", data, optional)[0]
    subsystem = struct.unpack_from("<H", data, optional + 68)[0]
    if machine != IMAGE_FILE_MACHINE_AMD64 or magic != PE32_PLUS_MAGIC:
        raise ValueError(f"not PE32+ x86-64 (machine=0x{machine:04x}, magic=0x{magic:04x})")
    if subsystem != EFI_APPLICATION_SUBSYSTEM:
        raise ValueError(f"not an EFI application (subsystem={subsystem})")
    if sections == 0:
        raise ValueError("PE image has no sections")
    return machine, magic, subsystem


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: validate-efi-pe.py BOOTX64.EFI", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    try:
        data = path.read_bytes()
        inspect_pe(data)
    except (OSError, ValueError, struct.error) as exc:
        print(f"[FAIL] {path.name}: {exc}", file=sys.stderr)
        return 1
    print(f"[PASS] {path.name}: PE32+ x86-64 EFI application ({len(data)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
