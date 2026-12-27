"""Compare declared component ABI profiles without loading native code.

This checks explicit compatibility declarations only. It does not inspect compiled
symbols, Rust layouts, calling conventions, or prove binary compatibility.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import tomllib
from pathlib import Path

PROFILE_NAME = "component-abi.toml"
HOST_PROFILE_NAME = "alpha-host-abi.toml"
MAX_PROFILE_BYTES = 32 * 1024
TRIPLE_RE = re.compile(r"^[a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+(?:-[a-z0-9_]+)*$")
SYMBOL_RE = re.compile(r"^[a-z][a-z0-9_]{0,127}$")


class AbiProfileError(ValueError):
    pass


def _load(path: Path, expected: set[str]) -> dict:
    if path.is_symlink() or not path.is_file():
        raise AbiProfileError(f"Required regular profile file missing or unsafe: {path.name}")
    raw = path.read_bytes()
    if len(raw) > MAX_PROFILE_BYTES:
        raise AbiProfileError(f"{path.name} exceeds 32 KiB.")
    try:
        value = tomllib.loads(raw.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise AbiProfileError(f"{path.name} is not valid UTF-8 TOML.") from exc
    if set(value) != expected:
        raise AbiProfileError(f"{path.name} has unsupported or missing keys.")
    return value


def _validate_profile(data: dict, label: str) -> dict:
    required = {
        "schema_version", "abi_major", "abi_minor", "target_triple",
        "pointer_width", "endianness", "rust_edition", "panic_strategy",
        "component_api", "required_symbols",
    }
    if set(data) != required:
        raise AbiProfileError(f"{label} keys do not match ABI profile schema v1.")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise AbiProfileError(f"{label} schema version is unsupported.")
    if type(data["abi_major"]) is not int or data["abi_major"] < 1:
        raise AbiProfileError(f"{label} ABI major must be a positive integer.")
    if type(data["abi_minor"]) is not int or data["abi_minor"] < 0:
        raise AbiProfileError(f"{label} ABI minor must be a non-negative integer.")
    if not isinstance(data["target_triple"], str) or not TRIPLE_RE.fullmatch(data["target_triple"]):
        raise AbiProfileError(f"{label} target triple is invalid.")
    if type(data["pointer_width"]) is not int or data["pointer_width"] not in {32, 64}:
        raise AbiProfileError(f"{label} pointer width must be 32 or 64.")
    if data["endianness"] not in {"little", "big"}:
        raise AbiProfileError(f"{label} endianness is invalid.")
    if data["rust_edition"] != "2021":
        raise AbiProfileError(f"{label} Rust edition is unsupported.")
    if data["panic_strategy"] != "abort":
        raise AbiProfileError(f"{label} requires panic_strategy=abort.")
    if data["component_api"] != "1":
        raise AbiProfileError(f"{label} component API version is unsupported.")
    symbols = data["required_symbols"]
    if not isinstance(symbols, list) or not symbols or len(symbols) > 128:
        raise AbiProfileError(f"{label} required_symbols must contain 1–128 entries.")
    if any(not isinstance(x, str) or not SYMBOL_RE.fullmatch(x) for x in symbols):
        raise AbiProfileError(f"{label} contains an invalid required symbol.")
    if len(symbols) != len(set(symbols)):
        raise AbiProfileError(f"{label} contains duplicate required symbols.")
    return data


def analyze_abi_profile(component_dir: str | Path, host_profile_path: str | Path) -> dict:
    component = Path(component_dir).expanduser()
    if component.is_symlink():
        raise AbiProfileError("Component directory must not be a symbolic link.")
    component = component.resolve(strict=True)
    if not component.is_dir():
        raise AbiProfileError("Component path must be a directory.")
    component_data = _validate_profile(
        _load(component / PROFILE_NAME, {
            "schema_version", "abi_major", "abi_minor", "target_triple",
            "pointer_width", "endianness", "rust_edition", "panic_strategy",
            "component_api", "required_symbols",
        }),
        "Component ABI profile",
    )
    host_data = _validate_profile(
        _load(Path(host_profile_path).expanduser(), {
            "schema_version", "abi_major", "abi_minor", "target_triple",
            "pointer_width", "endianness", "rust_edition", "panic_strategy",
            "component_api", "required_symbols",
        }),
        "Host ABI profile",
    )

    errors = []
    warnings = []
    for field in ("abi_major", "target_triple", "pointer_width", "endianness", "rust_edition", "panic_strategy", "component_api"):
        if component_data[field] != host_data[field]:
            errors.append({"code": "ABI_PROFILE_MISMATCH", "field": field,
                           "component": component_data[field], "host": host_data[field]})
    if component_data["abi_minor"] > host_data["abi_minor"]:
        errors.append({"code": "ABI_MINOR_REQUIRES_NEWER_HOST",
                       "component": component_data["abi_minor"], "host": host_data["abi_minor"]})
    missing = sorted(set(component_data["required_symbols"]) - set(host_data["required_symbols"]))
    if missing:
        errors.append({"code": "HOST_SYMBOLS_MISSING", "symbols": missing})
    extra = sorted(set(host_data["required_symbols"]) - set(component_data["required_symbols"]))
    if extra:
        warnings.append({"code": "HOST_HAS_ADDITIONAL_SYMBOLS", "symbols": extra})

    status = "INCOMPATIBLE" if errors else ("COMPATIBLE_WITH_WARNINGS" if warnings else "DECLARATION_MATCH")
    result = {
        "schema_version": 1,
        "status": status,
        "component": component.name,
        "component_profile": component_data,
        "host_profile": host_data,
        "errors": errors,
        "warnings": warnings,
        "limitations": [
            "Declaration comparison only; not a binary ABI proof.",
            "No ELF/Mach-O/PE symbol inspection or struct layout verification.",
            "No compiler invocation, library loading, code execution, or permission grant.",
            "The host profile must be generated from the actual target build environment by a trusted tool.",
        ],
        "code_loaded": False,
        "build_executed": False,
        "permissions_granted": False,
    }
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")
    result["report_sha256"] = hashlib.sha256(canonical).hexdigest()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare declared ALPHA component and host ABI profiles.")
    parser.add_argument("component_dir")
    parser.add_argument("--host-profile", required=True)
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        result = analyze_abi_profile(args.component_dir, args.host_profile)
    except (AbiProfileError, OSError, ValueError) as exc:
        parser.error(str(exc))
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output + "\n", encoding="utf-8")
    print(output)
    print("Declaration comparison only; no binary compatibility proof or code execution.")
    return 2 if result["status"] == "INCOMPATIBLE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
