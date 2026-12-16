#!/usr/bin/env python3
"""Regression tests for the PE/COFF EFI loader validator."""
import importlib.util
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("validate_efi_pe", ROOT / "validate-efi-pe.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def fixture(machine=0x8664, magic=0x020B, subsystem=10, signature=bytes((0x50, 0x45, 0, 0))):
    pe = 0x80
    optional_size = 0xF0
    data = bytearray(pe + 24 + optional_size)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, pe)
    data[pe:pe + 4] = signature
    struct.pack_into("<HHIIIHH", data, pe + 4, machine, 1, 0, 0, 0, optional_size, 0)
    struct.pack_into("<H", data, pe + 24, magic)
    struct.pack_into("<H", data, pe + 24 + 68, subsystem)
    return bytes(data)


def rejects(data, expected):
    try:
        module.inspect_pe(data)
    except ValueError as exc:
        assert expected in str(exc), (expected, str(exc))
    else:
        raise AssertionError(f"invalid PE accepted: {expected}")


module.inspect_pe(fixture())
rejects(fixture(signature=b"NOPE"), "invalid PE signature")
rejects(fixture(machine=0x014C), "not PE32+ x86-64")
rejects(fixture(magic=0x010B), "not PE32+ x86-64")
rejects(fixture(subsystem=3), "not an EFI application")
rejects(fixture()[:100], "PE header offset is outside")
print("[PASS] EFI PE validator regression tests")
