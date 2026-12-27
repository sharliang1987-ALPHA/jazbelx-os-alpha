#!/usr/bin/env python3
"""Fail-closed guard for owner-root material in the current ALPHA ISO pipeline.

The ISO pipeline is currently a development/candidate build. Until a reviewed
Ed25519 verifier is embedded and called by the boot path, no owner-root
manifest or installation private key may be copied into the image.
"""
from __future__ import annotations

import sys
from pathlib import Path

OVERLAY = Path(sys.argv[1] if len(sys.argv) > 1 else "alpha-layer/config/includes.chroot")
TARGET = Path(sys.argv[2] if len(sys.argv) > 2 else "jazbelx-os-alpha/build/config/includes.chroot")
MANIFEST_NAMES = {"owner-root.manifest", "platform-owner-root.manifest"}
PRIVATE_KEY_NAMES = {
    "owner-root.key", "owner-root.private", "owner-root.seed",
    "installation-root.key", "installation-root.private",
    "installation-root.seed",
}


def fail(message: str) -> None:
    print(f"[FAIL] {message}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    for root in (OVERLAY, TARGET):
        if not root.is_dir():
            fail(f"includes.chroot directory missing: {root}")
    violations: list[str] = []
    for root in (OVERLAY, TARGET):
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.name in MANIFEST_NAMES:
                violations.append(f"unverified owner-root manifest: {path}")
            if path.name in PRIVATE_KEY_NAMES:
                violations.append(f"installation private-key material: {path}")
    if violations:
        for item in violations:
            print(f"[FAIL] {item}", file=sys.stderr)
        fail("owner-root trust bootstrap is not production-ready; refusing to embed trust material")
    print("[PASS] No owner-root manifest or installation private key is embedded.")
    print("[INFO] This ISO remains an untrusted development/candidate image; owner administration stays disabled.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
