#!/usr/bin/env python3
"""Verify ALPHA's immutable reference images against their manifest.

This tool uses only the Python standard library and can run without Blender.
It exits non-zero on missing files, byte-count mismatches, or SHA-256 mismatches.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(reference_dir: Path) -> list[str]:
    manifest_path = reference_dir / "REFERENCE-MANIFEST.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    images = manifest.get("images")
    if not isinstance(images, list) or not images:
        raise ValueError("Manifest must contain a non-empty 'images' list")

    errors: list[str] = []
    seen: set[str] = set()
    for entry in images:
        filename = entry.get("filename")
        if not isinstance(filename, str) or not filename or filename in seen:
            errors.append(f"Invalid or duplicate filename in manifest: {filename!r}")
            continue
        seen.add(filename)
        path = reference_dir / filename
        if not path.is_file():
            errors.append(f"MISSING {filename}")
            continue
        expected_size = entry.get("bytes")
        expected_hash = entry.get("sha256")
        actual_size = path.stat().st_size
        actual_hash = sha256(path)
        if actual_size != expected_size:
            errors.append(f"SIZE MISMATCH {filename}: expected {expected_size}, got {actual_size}")
        if actual_hash != expected_hash:
            errors.append(f"SHA256 MISMATCH {filename}: expected {expected_hash}, got {actual_hash}")
        if actual_size == expected_size and actual_hash == expected_hash:
            print(f"OK {filename} ({actual_size} bytes, sha256 verified)")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reference-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "assets/alpha-agent-3d/references",
        help="Directory containing REFERENCE-MANIFEST.json and the original JPG files",
    )
    args = parser.parse_args()
    try:
        errors = verify(args.reference_dir)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(f"ERROR {error}", file=sys.stderr)
        return 1
    print("PASS: all original reference images match the manifest.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
