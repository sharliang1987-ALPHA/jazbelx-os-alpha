#!/usr/bin/env python3
"""Offline packer for ALPHAROT v1 owner-root manifests.

This tool never handles private keys and never claims to verify Ed25519.
The installation-authority signature must be produced by an offline signer
over DOMAIN || manifest_prefix, then supplied as exactly 64 raw bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import tempfile
import struct
import sys
from pathlib import Path

MAGIC = b"ALPHAROT"
VERSION = 1
DOMAIN = b"JAZBELX-ALPHA-OWNER-ROOT-MANIFEST-V1\0"
SIGNATURE_BYTES = 64
PUBLIC_KEY_BYTES = 32
MAX_MANIFEST_BYTES = 256
KEY_ID_RE = re.compile(rb"^[a-z][a-z0-9_.-]{0,95}$")


class ManifestError(ValueError):
    pass


def build_prefix(key_id: bytes, public_key: bytes) -> bytes:
    if not KEY_ID_RE.fullmatch(key_id):
        raise ManifestError("key_id must be 1-96 lowercase ASCII characters [a-z0-9_.-]")
    if len(public_key) != PUBLIC_KEY_BYTES:
        raise ManifestError("Ed25519 public key must be exactly 32 raw bytes")
    return MAGIC + struct.pack(">H", VERSION) + bytes((len(key_id),)) + key_id + public_key


def parse_manifest(data: bytes) -> tuple[str, bytes, bytes]:
    minimum = len(MAGIC) + 2 + 1 + 1 + PUBLIC_KEY_BYTES + SIGNATURE_BYTES
    if len(data) < minimum or len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError("manifest length outside canonical bounds")
    if data[:8] != MAGIC:
        raise ManifestError("wrong manifest magic")
    version = struct.unpack(">H", data[8:10])[0]
    if version != VERSION:
        raise ManifestError("unsupported manifest version")
    key_len = data[10]
    if not 1 <= key_len <= 96:
        raise ManifestError("invalid key_id length")
    prefix_end = 11 + key_len + PUBLIC_KEY_BYTES
    if prefix_end + SIGNATURE_BYTES != len(data):
        raise ManifestError("truncated or trailing manifest bytes")
    key_id_raw = data[11:11 + key_len]
    if not KEY_ID_RE.fullmatch(key_id_raw):
        raise ManifestError("invalid key_id")
    public_key = data[11 + key_len:prefix_end]
    signature = data[prefix_end:]
    return key_id_raw.decode("ascii"), public_key, signature


def write_new_file(path: str, data: bytes) -> None:
    """Atomically publish a new private file without following or replacing a destination."""
    destination = Path(path)
    parent = destination.parent if str(destination.parent) else Path(".")
    temporary_path = None
    directory_fd = None
    try:
        fd, temporary_path = tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=".tmp", dir=str(parent)
        )
        with os.fdopen(fd, "wb", closefd=True) as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), 0o600)
            os.fsync(stream.fileno())
        # A hard link publishes the complete inode atomically and fails if any
        # destination entry (including a symlink) already exists.
        os.link(temporary_path, path, follow_symlinks=False)
        os.unlink(temporary_path)
        temporary_path = None
        directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        directory_fd = os.open(str(parent), directory_flags)
        os.fsync(directory_fd)
    except BaseException:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass
        raise
    finally:
        if directory_fd is not None:
            os.close(directory_fd)

def command_prepare(args: argparse.Namespace) -> None:
    try:
        public_key = bytes.fromhex(args.public_key_hex)
    except ValueError as exc:
        raise ManifestError("public key must be hexadecimal") from exc
    prefix = build_prefix(args.key_id.encode("ascii"), public_key)
    if Path(args.prefix_out).absolute() == Path(args.signing_message_out).absolute():
        raise ManifestError("prefix and signing-message outputs must be different files")
    write_new_file(args.prefix_out, prefix)
    try:
        write_new_file(args.signing_message_out, DOMAIN + prefix)
    except BaseException:
        try:
            Path(args.prefix_out).unlink()
        except OSError:
            pass
        raise
    print(f"Prepared ALPHAROT v1 signing request; public-key SHA256={hashlib.sha256(public_key).hexdigest()}")
    print("Sign the exact signing-message file offline with the installation authority; do not place its private key in Git or CI.")


def command_assemble(args: argparse.Namespace) -> None:
    prefix = Path(args.prefix).read_bytes()
    signature = Path(args.signature).read_bytes()
    # Reuse the parser's canonical prefix checks before appending a signature.
    if len(prefix) < 11 or prefix[:8] != MAGIC or struct.unpack(">H", prefix[8:10])[0] != VERSION:
        raise ManifestError("invalid manifest prefix")
    key_len = prefix[10]
    if not 1 <= key_len <= 96 or len(prefix) != 11 + key_len + PUBLIC_KEY_BYTES:
        raise ManifestError("non-canonical manifest prefix")
    if not KEY_ID_RE.fullmatch(prefix[11:11 + key_len]):
        raise ManifestError("invalid key_id")
    if len(signature) != SIGNATURE_BYTES:
        raise ManifestError("signature must be exactly 64 raw bytes")
    manifest = prefix + signature
    parse_manifest(manifest)
    write_new_file(args.output, manifest)
    print(f"Wrote canonical ALPHAROT v1 manifest ({len(manifest)} bytes).")


def command_inspect(args: argparse.Namespace) -> None:
    data = Path(args.manifest).read_bytes()
    key_id, public_key, _ = parse_manifest(data)
    print(f"format=ALPHAROT")
    print(f"version={VERSION}")
    print(f"key_id={key_id}")
    print(f"public_key_sha256={hashlib.sha256(public_key).hexdigest()}")
    print(f"manifest_bytes={len(data)}")
    print("signature=present (not cryptographically verified by this tool)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="create prefix and exact offline signing message")
    prepare.add_argument("--key-id", required=True)
    prepare.add_argument("--public-key-hex", required=True)
    prepare.add_argument("--prefix-out", required=True)
    prepare.add_argument("--signing-message-out", required=True)
    prepare.set_defaults(func=command_prepare)
    assemble = sub.add_parser("assemble", help="append an offline 64-byte signature")
    assemble.add_argument("--prefix", required=True)
    assemble.add_argument("--signature", required=True)
    assemble.add_argument("--output", required=True)
    assemble.set_defaults(func=command_assemble)
    inspect = sub.add_parser("inspect", help="inspect structure only; does not verify trust")
    inspect.add_argument("--manifest", required=True)
    inspect.set_defaults(func=command_inspect)
    args = parser.parse_args()
    try:
        args.func(args)
    except (ManifestError, OSError, UnicodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
